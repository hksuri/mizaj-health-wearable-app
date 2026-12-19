"""Mizaj Google Health ingest CLI."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Annotated

import typer

from ingest import __version__
from ingest.auth_flow import run_auth
from ingest.client import GoogleHealthClient
from ingest.credentials import CredentialsError, load_oauth_client
from ingest.identity import AccountNotLinked, IdentityError
from ingest.oauth import OAuthError
from ingest.pipeline import PipelineError, build_from_bronze, pull_range, sync_from_checkpoint
from ingest.settings import credentials_path, data_dir
from ingest.token_store import ReauthRequired, TokenStore

app = typer.Typer(help="Mizaj Google Health ingest CLI", no_args_is_help=True)


def _die(message: str, code: int = 1) -> None:
    typer.echo(message, err=True)
    raise typer.Exit(code)


@app.command()
def version() -> None:
    """Print package version."""
    typer.echo(__version__)


@app.command()
def auth(
    credentials: Annotated[
        Path | None,
        typer.Option(
            "--credentials",
            help="Path to the OAuth client JSON (default ~/.config/mizaj/client_secret.json).",
        ),
    ] = None,
    redirect_uri: Annotated[
        str | None,
        typer.Option(
            "--redirect-uri",
            help="Must match an Authorized redirect URI on the Web client.",
        ),
    ] = None,
    paste: Annotated[
        bool,
        typer.Option(
            "--paste/--no-paste",
            help="Paste the redirected URL instead of using a localhost listener.",
        ),
    ] = False,
) -> None:
    """Run Google OAuth, store the refresh token, and verify Google Health identity."""
    try:
        tokens = run_auth(
            credentials=credentials,
            redirect=redirect_uri,
            paste=True if paste else None,
        )
    except CredentialsError as exc:
        _die(str(exc))
    except AccountNotLinked as exc:
        _die(str(exc))
    except (OAuthError, IdentityError, ReauthRequired) as exc:
        _die(str(exc))
    typer.echo(
        "Auth succeeded. Refresh token stored in the OS keychain "
        f"(service mizaj-google-health, user {tokens.health_user_id})."
    )


def _client() -> GoogleHealthClient:
    path = credentials_path()
    oauth = load_oauth_client(path)
    return GoogleHealthClient(oauth, TokenStore())


@app.command()
def backfill(
    since: Annotated[str, typer.Option("--since", help="Inclusive start date YYYY-MM-DD.")],
    build: Annotated[
        bool,
        typer.Option("--build/--no-build", help="Rebuild silver and gold after pull."),
    ] = True,
) -> None:
    """Pull v1 data types from --since through today into bronze, then optionally build."""
    try:
        start = date.fromisoformat(since)
    except ValueError:
        _die("--since must be YYYY-MM-DD.")
        return
    client = _client()
    try:
        pull_range(client, start, data_root=data_dir())
        if build:
            published = build_from_bronze(data_dir())
            typer.echo(f"Published gold at {published}")
        else:
            typer.echo("Bronze pull complete.")
    except (CredentialsError, ReauthRequired, PipelineError) as exc:
        _die(str(exc))
    finally:
        client.close()


@app.command()
def sync(
    build: Annotated[bool, typer.Option("--build/--no-build")] = True,
) -> None:
    """Incremental pull from the last checkpoint through today."""
    client = _client()
    try:
        start = sync_from_checkpoint(client, data_root=data_dir())
        typer.echo(f"Synced from {start.isoformat()}.")
        if build:
            published = build_from_bronze(data_dir())
            typer.echo(f"Published gold at {published}")
    except (CredentialsError, ReauthRequired, PipelineError) as exc:
        _die(str(exc))
    finally:
        client.close()


@app.command()
def build() -> None:
    """Rebuild silver Parquet and publish gold DuckDB from existing bronze."""
    try:
        published = build_from_bronze(data_dir())
    except Exception as exc:  # noqa: BLE001
        _die(str(exc))
        return
    typer.echo(f"Published gold at {published}")


if __name__ == "__main__":
    app()
