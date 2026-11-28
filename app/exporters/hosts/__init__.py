"""Concrete media hosts for publish targets that embed media by URL (Telegraph)."""

from app.exporters.hosts.nas import NasMediaHost, configure_from_env

__all__ = ["NasMediaHost", "configure_from_env"]
