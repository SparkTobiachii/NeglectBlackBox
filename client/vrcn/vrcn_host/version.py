"""vrcn_host.version - the three version numbers of Nebula (named VRCN until host 2.0.0) (no imports: read by the build, the installer and the tests without Qt).

HOST_VERSION      the public host program (GitHub release tag `nebula-v<HOST_VERSION>`; `vrcn-v` up to 1.3.4); the bot compares it with `min_host`.
CONTRACTS_VERSION the plugin contract in `vrcn_host.contracts` (frozen after step 0): the package refuses a host whose contract differs
                  (`vrcn_pkg.contracts_check.check`), the bot refuses a package whose `contracts` differs from the host's.
PKG_PUBKEY        the Ed25519 verify key (base64) of the package signing key `VRCN_PKG_SIGNING_KEY`; `package.verify()` checks `manifest.sig` with it.
                  The release verify key goes here before the first host release; an empty value means "no package is ever accepted" (stage 1 only)."""

HOST_VERSION = "2.0.0"
CONTRACTS_VERSION = 1
PKG_PUBKEY = "jEz9J0UvkRjiyXa8xgcfPsQvIkl7Xm/3mw30mpJ+s9Y="  # base64 Ed25519 verify key of the package signing key - the release verify key goes here (never the seed)
