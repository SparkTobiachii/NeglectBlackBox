"""vrcn_host - stage 1 of Nebula (named VRCN up to host 1.3.4), the Neglect companion program for VRChat (PySide6, Windows).

The host is public (repository ztvx/NeglectBlackBox, copied 1:1 from client/vrcn of the private NeglectBot repository by scripts/vrcn_sync_public.py).
It holds no Neglect logic and no Neglect data: Discord login, device key + request, updater, status window, and the loader of stage 2 (the signed
package `vrcn_pkg`, which the bot hands out to approved staff devices only). The contract between the two is `vrcn_host.contracts`."""

from vrcn_host.version import CONTRACTS_VERSION, HOST_VERSION

__all__ = ["CONTRACTS_VERSION", "HOST_VERSION"]
