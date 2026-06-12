#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "boto3>=1.34,<2",
#     "tqdm>=4.66,<5",
# ]
# ///
"""
Télécharge récursivement un préfixe S3/MinIO dans le stockage local
d'un service VSCode SSPCloud, puis crée une archive ZIP.

Configuration par défaut :
    s3://projet-production-ecrits-depp/production_ecrite_2024/

Exemples :
    python telecharger_dossier_s3_sspcloud.py

    python telecharger_dossier_s3_sspcloud.py \
        --exclude "archives" \
        --exclude "donnees_temporaires/brutes"

    python telecharger_dossier_s3_sspcloud.py \
        --destination "./mes_exports/production_ecrite_2024" \
        --workers 12

Les chemins fournis à --exclude sont relatifs au préfixe S3.
Par exemple, --exclude "archives/2022" exclut :
    s3://.../production_ecrite_2024/archives/2022/
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Iterable
from urllib.parse import urlparse

try:
    import boto3
    from boto3.s3.transfer import TransferConfig
    from botocore.config import Config
    from botocore.exceptions import (
        BotoCoreError,
        ClientError,
        NoCredentialsError,
        PartialCredentialsError,
    )
    from tqdm import tqdm
except ImportError as exc:
    missing = getattr(exc, "name", "une dépendance")
    raise SystemExit(
        f"Dépendance manquante : {missing}\n"
        "Exécutez ce script avec uv :\n"
        "  uv run telecharger_dossier_s3_sspcloud.py"
    ) from exc


# ---------------------------------------------------------------------------
# CONFIGURATION PAR DÉFAUT — modifiable ici ou via les options de la commande
# ---------------------------------------------------------------------------

DEFAULT_SOURCE_S3_URI = (
    "s3://projet-production-ecrits-depp/production_ecrite_2024/"
)

DEFAULT_DESTINATION = Path("./telechargements/production_ecrite_2024")

# Sous-dossiers à ignorer, relativement à production_ecrite_2024/.
# Exemples :
# DEFAULT_EXCLUDES = ["archives", "donnees_temporaires/brutes"]
DEFAULT_EXCLUDES: list[str] = []

DEFAULT_MAX_WORKERS = 8
DEFAULT_CREATE_ZIP = True


@dataclass(frozen=True)
class S3Object:
    key: str
    relative_path: str
    size: int


@dataclass
class DownloadResult:
    key: str
    relative_path: str
    size: int
    success: bool
    local_path: str | None = None
    error: str | None = None


class AggregateProgress:
    """Callback thread-safe pour la progression cumulée de plusieurs fichiers."""

    def __init__(self, progress_bar: tqdm) -> None:
        self.progress_bar = progress_bar
        self.transferred = 0
        self._lock = threading.Lock()

    def __call__(self, bytes_amount: int) -> None:
        with self._lock:
            self.transferred += bytes_amount
            self.progress_bar.update(bytes_amount)

    def rollback(self) -> None:
        """Retire de la barre les octets d'un téléchargement finalement échoué."""
        with self._lock:
            if self.transferred:
                self.progress_bar.update(-self.transferred)
                self.transferred = 0


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Télécharge récursivement un dossier S3/MinIO du SSPCloud "
            "et crée éventuellement une archive ZIP."
        )
    )
    parser.add_argument(
        "--source",
        default=DEFAULT_SOURCE_S3_URI,
        help=f"URI source S3 (défaut : {DEFAULT_SOURCE_S3_URI})",
    )
    parser.add_argument(
        "--destination",
        type=Path,
        default=DEFAULT_DESTINATION,
        help=f"Répertoire local (défaut : {DEFAULT_DESTINATION})",
    )
    parser.add_argument(
        "--endpoint",
        default=None,
        help=(
            "Endpoint S3 explicite. Par défaut, utilise AWS_S3_ENDPOINT "
            "du service SSPCloud."
        ),
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=None,
        metavar="SOUS_DOSSIER",
        help=(
            "Sous-dossier relatif à exclure. Option répétable, par exemple "
            '--exclude "archives" --exclude "temp/brut".'
        ),
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_MAX_WORKERS,
        help=f"Nombre de téléchargements parallèles (défaut : {DEFAULT_MAX_WORKERS})",
    )
    parser.add_argument(
        "--zip-path",
        type=Path,
        default=None,
        help=(
            "Chemin de l'archive ZIP. Par défaut : "
            "<destination>.zip, à côté du dossier téléchargé."
        ),
    )
    parser.add_argument(
        "--no-zip",
        action="store_true",
        help="Ne pas créer d'archive ZIP.",
    )
    return parser.parse_args()


def parse_s3_uri(uri: str) -> tuple[str, str]:
    parsed = urlparse(uri)
    if parsed.scheme.lower() != "s3" or not parsed.netloc:
        raise ValueError(
            "La source doit être une URI de la forme "
            "s3://nom-du-bucket/chemin/du/dossier/"
        )

    bucket = parsed.netloc
    prefix = parsed.path.lstrip("/")

    # Un slash final évite que le préfixe "dossier" récupère aussi
    # des clés telles que "dossier_bis/fichier.csv".
    if prefix and not prefix.endswith("/"):
        prefix += "/"

    return bucket, prefix


def normalize_endpoint(explicit_endpoint: str | None) -> str:
    raw_endpoint = (
        explicit_endpoint
        or os.getenv("AWS_S3_ENDPOINT")
        or os.getenv("AWS_ENDPOINT_URL")
        or os.getenv("S3_ENDPOINT_URL")
    )

    if not raw_endpoint:
        raise RuntimeError(
            "Endpoint S3 introuvable. La variable AWS_S3_ENDPOINT n'est pas "
            "définie. Relancez un service SSPCloud avec accès MinIO à jour, "
            "ou utilisez --endpoint https://..."
        )

    raw_endpoint = raw_endpoint.strip().rstrip("/")
    if not raw_endpoint.startswith(("http://", "https://")):
        raw_endpoint = "https://" + raw_endpoint

    return raw_endpoint


def normalize_exclusions(exclusions: Iterable[str]) -> list[str]:
    normalized: list[str] = []

    for exclusion in exclusions:
        value = exclusion.replace("\\", "/").strip().strip("/")
        if not value or value == ".":
            continue

        parts = PurePosixPath(value).parts
        if ".." in parts:
            raise ValueError(
                f"Exclusion non valide (segment '..' interdit) : {exclusion!r}"
            )

        if value not in normalized:
            normalized.append(value)

    return normalized


def is_excluded(relative_path: str, exclusions: list[str]) -> bool:
    """
    Une exclusion "archives/2022" ignore ce chemin exact et tout ce qui
    se trouve en dessous.
    """
    relative_path = relative_path.strip("/")
    return any(
        relative_path == exclusion
        or relative_path.startswith(exclusion + "/")
        for exclusion in exclusions
    )


def create_s3_client(endpoint_url: str, workers: int):
    session = boto3.session.Session()
    credentials = session.get_credentials()

    if credentials is None:
        raise NoCredentialsError()

    frozen = credentials.get_frozen_credentials()
    if not frozen.access_key or not frozen.secret_key:
        raise PartialCredentialsError(
            provider="variables d'environnement SSPCloud",
            cred_var="AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY",
        )

    client_config = Config(
        signature_version="s3v4",
        max_pool_connections=max(workers + 4, 10),
        connect_timeout=20,
        read_timeout=120,
        retries={
            "mode": "standard",
            "total_max_attempts": 8,
        },
        s3={
            # MinIO fonctionne de façon fiable en adressage path-style.
            "addressing_style": "path",
        },
    )

    return session.client(
        "s3",
        endpoint_url=endpoint_url,
        config=client_config,
    )


def list_objects(
    s3_client,
    bucket: str,
    prefix: str,
    exclusions: list[str],
    logger: logging.Logger,
) -> tuple[list[S3Object], int, int]:
    objects: list[S3Object] = []
    excluded_count = 0
    paginator = s3_client.get_paginator("list_objects_v2")

    with tqdm(
        desc="Inventaire S3",
        unit=" fichier",
        dynamic_ncols=True,
    ) as progress:
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for item in page.get("Contents", []):
                key = item["Key"]
                size = int(item.get("Size", 0))

                # Les objets finissant par "/" sont des marqueurs de dossier.
                if key.endswith("/"):
                    continue

                relative_path = key[len(prefix):] if prefix else key
                relative_path = relative_path.lstrip("/")

                if not relative_path:
                    continue

                if is_excluded(relative_path, exclusions):
                    excluded_count += 1
                    logger.info("EXCLU | s3://%s/%s", bucket, key)
                    continue

                objects.append(
                    S3Object(
                        key=key,
                        relative_path=relative_path,
                        size=size,
                    )
                )
                progress.update(1)

    total_size = sum(obj.size for obj in objects)
    return objects, total_size, excluded_count


def safe_local_path(destination: Path, relative_path: str) -> Path:
    """
    Convertit une clé S3 relative en chemin local et empêche toute sortie
    du répertoire de destination.
    """
    posix_path = PurePosixPath(relative_path)

    if posix_path.is_absolute() or ".." in posix_path.parts:
        raise ValueError(f"Chemin S3 non sûr : {relative_path!r}")

    target = destination.joinpath(*posix_path.parts)
    destination_resolved = destination.resolve()
    target_resolved = target.resolve(strict=False)

    try:
        target_resolved.relative_to(destination_resolved)
    except ValueError as exc:
        raise ValueError(
            f"Le chemin sort du dossier de destination : {relative_path!r}"
        ) from exc

    return target


def download_one(
    s3_client,
    bucket: str,
    obj: S3Object,
    destination: Path,
    progress_bar: tqdm,
    transfer_config: TransferConfig,
    logger: logging.Logger,
) -> DownloadResult:
    callback = AggregateProgress(progress_bar)

    try:
        local_path = safe_local_path(destination, obj.relative_path)
        local_path.parent.mkdir(parents=True, exist_ok=True)

        # Téléchargement atomique : on n'écrase le fichier final qu'après succès.
        temporary_path = local_path.with_name(local_path.name + ".part")
        temporary_path.unlink(missing_ok=True)

        s3_client.download_file(
            Bucket=bucket,
            Key=obj.key,
            Filename=str(temporary_path),
            Callback=callback,
            Config=transfer_config,
        )

        # Vérification simple de complétude.
        downloaded_size = temporary_path.stat().st_size
        if downloaded_size != obj.size:
            raise IOError(
                f"taille inattendue : {downloaded_size} octets reçus, "
                f"{obj.size} attendus"
            )

        # os.replace écrase le fichier existant, conformément au choix demandé.
        os.replace(temporary_path, local_path)

        logger.info(
            "OK | %s octets | s3://%s/%s -> %s",
            obj.size,
            bucket,
            obj.key,
            local_path,
        )
        return DownloadResult(
            key=obj.key,
            relative_path=obj.relative_path,
            size=obj.size,
            success=True,
            local_path=str(local_path),
        )

    except Exception as exc:  # On continue les autres téléchargements.
        callback.rollback()

        try:
            if "temporary_path" in locals():
                temporary_path.unlink(missing_ok=True)
        except OSError:
            pass

        error_message = f"{type(exc).__name__}: {exc}"
        logger.exception(
            "ECHEC | s3://%s/%s | %s",
            bucket,
            obj.key,
            error_message,
        )
        tqdm.write(f"Échec : s3://{bucket}/{obj.key} — {error_message}")

        return DownloadResult(
            key=obj.key,
            relative_path=obj.relative_path,
            size=obj.size,
            success=False,
            error=error_message,
        )


def create_zip_archive(
    successful_results: list[DownloadResult],
    destination: Path,
    zip_path: Path,
    logger: logging.Logger,
) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)

    # Évite d'inclure accidentellement l'archive dans elle-même.
    if zip_path.resolve(strict=False).is_relative_to(destination.resolve()):
        raise ValueError(
            "L'archive ZIP doit être créée à l'extérieur du dossier téléchargé."
        )

    temporary_zip = zip_path.with_name(zip_path.name + ".part")
    temporary_zip.unlink(missing_ok=True)

    try:
        with zipfile.ZipFile(
            temporary_zip,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=1,
            allowZip64=True,
        ) as archive:
            with tqdm(
                total=len(successful_results),
                desc="Création du ZIP",
                unit=" fichier",
                dynamic_ncols=True,
            ) as progress:
                for result in successful_results:
                    if result.local_path is None:
                        continue
                    local_path = Path(result.local_path)
                    archive.write(
                        local_path,
                        arcname=local_path.relative_to(destination),
                    )
                    progress.update(1)

        os.replace(temporary_zip, zip_path)
        logger.info("ARCHIVE OK | %s", zip_path)

    except Exception:
        temporary_zip.unlink(missing_ok=True)
        raise


def configure_logger(log_path: Path) -> logging.Logger:
    logger = logging.getLogger("s3_download")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    )
    logger.addHandler(file_handler)
    return logger


def human_size(size_bytes: int) -> str:
    value = float(size_bytes)
    units = ["o", "Kio", "Mio", "Gio", "Tio", "Pio"]

    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.2f} {unit}"
        value /= 1024

    return f"{size_bytes} o"


def main() -> int:
    args = parse_arguments()

    if args.workers < 1:
        print("Erreur : --workers doit être supérieur ou égal à 1.", file=sys.stderr)
        return 1

    try:
        bucket, prefix = parse_s3_uri(args.source)
        endpoint_url = normalize_endpoint(args.endpoint)

        exclusions = normalize_exclusions(
            DEFAULT_EXCLUDES if args.exclude is None else args.exclude
        )

        destination = args.destination.expanduser().resolve()
        destination.mkdir(parents=True, exist_ok=True)

        create_zip = DEFAULT_CREATE_ZIP and not args.no_zip
        zip_path = (
            args.zip_path.expanduser().resolve()
            if args.zip_path
            else destination.with_suffix(".zip")
        )

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_parent = destination.parent
        log_path = output_parent / f"journal_telechargement_{timestamp}.log"
        report_path = output_parent / f"rapport_telechargement_{timestamp}.json"
        logger = configure_logger(log_path)

        print(f"Source       : s3://{bucket}/{prefix}")
        print(f"Endpoint     : {endpoint_url}")
        print(f"Destination  : {destination}")
        print(f"Archive ZIP  : {zip_path if create_zip else 'désactivée'}")
        print(f"Parallélisme : {args.workers} téléchargement(s)")
        print(
            "Exclusions   : "
            + (", ".join(exclusions) if exclusions else "aucune")
        )
        print(f"Journal      : {log_path}")
        print()

        logger.info("DEBUT")
        logger.info("SOURCE | s3://%s/%s", bucket, prefix)
        logger.info("ENDPOINT | %s", endpoint_url)
        logger.info("DESTINATION | %s", destination)
        logger.info("EXCLUSIONS | %s", exclusions)

        s3_client = create_s3_client(endpoint_url, args.workers)

        print("Analyse du contenu distant…")
        objects, total_size, excluded_count = list_objects(
            s3_client=s3_client,
            bucket=bucket,
            prefix=prefix,
            exclusions=exclusions,
            logger=logger,
        )

        if not objects:
            print(
                "Aucun fichier à télécharger sous ce préfixe "
                "(ou tous les fichiers ont été exclus)."
            )
            logger.warning("AUCUN FICHIER A TELECHARGER")
            return 0

        print(f"Fichiers retenus : {len(objects):,}".replace(",", " "))
        print(f"Fichiers exclus  : {excluded_count:,}".replace(",", " "))
        print(f"Volume total     : {human_size(total_size)}")

        # Pour créer le ZIP, il faut en première approximation l'espace du
        # téléchargement + celui de l'archive. La compression réelle varie.
        free_space = shutil.disk_usage(output_parent).free
        estimated_space = total_size * (2 if create_zip else 1)
        if free_space < estimated_space:
            warning = (
                "ATTENTION : l'espace libre semble inférieur à l'estimation "
                f"nécessaire ({human_size(free_space)} libres contre environ "
                f"{human_size(estimated_space)})."
            )
            print(warning)
            logger.warning(warning)

        transfer_config = TransferConfig(
            use_threads=False,  # parallélisme géré au niveau des fichiers
            max_concurrency=1,
        )

        results: list[DownloadResult] = []

        print("\nTéléchargement…")
        with tqdm(
            total=total_size,
            desc="Téléchargement",
            unit="o",
            unit_scale=True,
            unit_divisor=1024,
            dynamic_ncols=True,
        ) as progress_bar:
            with ThreadPoolExecutor(max_workers=args.workers) as executor:
                future_to_object = {
                    executor.submit(
                        download_one,
                        s3_client,
                        bucket,
                        obj,
                        destination,
                        progress_bar,
                        transfer_config,
                        logger,
                    ): obj
                    for obj in objects
                }

                for future in as_completed(future_to_object):
                    # download_one capture déjà ses erreurs pour permettre
                    # la poursuite des autres téléchargements.
                    results.append(future.result())

        successful = sorted(
            (result for result in results if result.success),
            key=lambda result: result.relative_path,
        )
        failed = sorted(
            (result for result in results if not result.success),
            key=lambda result: result.relative_path,
        )

        archive_created = False
        archive_error: str | None = None

        if create_zip and successful:
            print("\nCréation de l'archive ZIP…")
            try:
                create_zip_archive(
                    successful_results=successful,
                    destination=destination,
                    zip_path=zip_path,
                    logger=logger,
                )
                archive_created = True
            except Exception as exc:
                archive_error = f"{type(exc).__name__}: {exc}"
                logger.exception("ECHEC ARCHIVE | %s", archive_error)
                print(f"Échec de la création du ZIP : {archive_error}")

        report = {
            "date": datetime.now().isoformat(timespec="seconds"),
            "source": f"s3://{bucket}/{prefix}",
            "endpoint": endpoint_url,
            "destination": str(destination),
            "exclusions": exclusions,
            "workers": args.workers,
            "files_listed": len(objects) + excluded_count,
            "files_excluded": excluded_count,
            "files_selected": len(objects),
            "bytes_selected": total_size,
            "files_downloaded": len(successful),
            "bytes_downloaded": sum(result.size for result in successful),
            "files_failed": len(failed),
            "failures": [asdict(result) for result in failed],
            "zip_requested": create_zip,
            "zip_created": archive_created,
            "zip_path": str(zip_path) if archive_created else None,
            "zip_error": archive_error,
            "log_path": str(log_path),
        }

        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.info("RAPPORT | %s", report_path)
        logger.info(
            "FIN | succes=%s | echecs=%s | zip=%s",
            len(successful),
            len(failed),
            archive_created,
        )

        print("\nRésumé")
        print(f"  Téléchargés : {len(successful):,}".replace(",", " "))
        print(f"  Échecs      : {len(failed):,}".replace(",", " "))
        print(f"  Dossier     : {destination}")
        if archive_created:
            print(f"  Archive     : {zip_path}")
        print(f"  Journal     : {log_path}")
        print(f"  Rapport JSON: {report_path}")

        if failed or archive_error:
            print(
                "\nLe traitement est terminé avec des erreurs. "
                "Consultez le journal et le rapport JSON."
            )
            return 2

        print("\nTraitement terminé avec succès.")
        return 0

    except NoCredentialsError:
        print(
            "Erreur : aucun identifiant S3 n'a été trouvé dans "
            "l'environnement du service SSPCloud.",
            file=sys.stderr,
        )
        return 1
    except PartialCredentialsError as exc:
        print(f"Erreur d'identifiants S3 incomplets : {exc}", file=sys.stderr)
        return 1
    except ClientError as exc:
        error = exc.response.get("Error", {})
        code = error.get("Code", "ClientError")
        message = error.get("Message", str(exc))
        print(f"Erreur S3 [{code}] : {message}", file=sys.stderr)
        return 1
    except (BotoCoreError, ValueError, RuntimeError, OSError) as exc:
        print(f"Erreur : {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterruption demandée par l'utilisateur.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
