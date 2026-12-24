# Installation

Shisan can be installed with mise, from a release archive or with Nix. This page shows how, on which systems, and what an archive holds.

Releases from v1.0.0 on carry an archive for each supported system. The commands for mise and for installing by hand work once the version is on the [releases page](https://github.com/shichirouji21/shisan/releases). Nix needs no release.

After installing, write a [configuration](configuration.md).

## Systems

| System | Each release is tested on | Not tested |
|---|---|---|
| macOS on Apple Silicon (ARM64) | macOS 15 | other versions; the program declares macOS 12 as the oldest |
| Linux on ARM64 and x86-64 | Ubuntu 24.04 and, without a network, Alpine 3.23, Debian 10 and Ubuntu 16.04 in containers | other distributions |

Intel Macs are not supported: there is no archive for them, and the pinned nixpkgs of the flake does not cover them.

The program needs these things from the system:

- **A CA bundle.** Shisan verifies every certificate against the file that `SSL_CERT_FILE` names or, if that is not set, against the system's bundle in one of the [usual places](data-sources-and-privacy.md#connections). macOS brings one. On Linux it is usually the package `ca-certificates`, which small container images lack. Without a bundle Shisan contacts nobody and says so. The archives contain no certificates.
- **On macOS, libraries of macOS itself:** libSystem, libiconv, libcharset, libffi and the Security framework.
- **On Linux, the files that say how names are resolved:** the program is static and uses no library of the distribution. It reads `/etc/resolv.conf` and `/etc/hosts` itself and ignores plugins that `/etc/nsswitch.conf` names.

## mise

```sh
mise use -g github:shichirouji21/shisan
```

mise picks the archive for your system and compares the download with the checksum that the release gives for it. `shisan` is then on the `PATH` of every shell in which mise is [activated](https://mise.jdx.dev/getting-started.html). In another shell, `mise exec -- shisan` runs it.

A command without a version gets a new release only when it is 24 hours old, because mise holds younger ones back (seen with mise 2026.12.16). To get a release at once, or to stay on one, name the version.

## mise, a fixed version

```sh
mise use -g github:shichirouji21/shisan@1.0.0
```

## A release archive by hand

Download the archive for your system and the checksums of the release, and compare them:

```sh
version=1.0.0
os=$(uname -s | sed 's/Darwin/macos/;s/Linux/linux/')
arch=$(uname -m | sed 's/aarch64/arm64/;s/x86_64/x64/')
archive=shisan-v$version-$os-$arch.tar.gz
release=https://github.com/shichirouji21/shisan/releases/download/v$version
directory=$HOME/.local/opt/shisan-$version
sha256() { if command -v sha256sum > /dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
curl -fLO "$release/$archive" && curl -fLO "$release/SHA256SUMS" &&
  grep " $archive\$" SHA256SUMS | sha256 -c -
```

Go on only if the last line is the name of the archive and `OK`. Then unpack it into a new directory. The command stops if the directory already exists:

```sh
mkdir -p "$HOME/.local/opt" && mkdir "$directory" && tar -xzf "$archive" -C "$directory"
```

Shisan is now installed, but your shell cannot find it yet. Link it into a directory that is on your `PATH`, for example:

```sh
mkdir -p "$HOME/.local/bin" && ln -s "$directory/bin/shisan" "$HOME/.local/bin/shisan"
```

`ln` does not replace an existing file. If it says that there is one, look at what it is. To switch to a new version, first remove the link of the old one.

Try it:

```sh
"$HOME/.local/bin/shisan" --version
```

To remove Shisan, delete the link and the directory.

The macOS program is signed ad hoc and not notarized. Downloads with `curl` and with mise are tested. A browser marks what it downloads as quarantined, and macOS may then refuse to run it; that route is not tested.

## What an archive holds

```text
bin/shisan                   the program
licenses/NOTICE.md           what is in the archive, and under which licences
licenses/COMPONENTS.tsv      every project whose code is in the program
licenses/BUILD-INFO.json     commit, tools and checksum of this build
licenses/RELINKING.md        how to build Shisan with a changed GMP
licenses/shisan, gmp, haskell, ghc, works
                             the licence texts and notices
licenses/sources             the source of Shisan, of GMP and of every Haskell package
```

Keep the directory together: the notices and sources belong to the program. The program itself does not read them, and the directory can be moved.

## Nix

Run Shisan without installing it:

```sh
nix run github:shichirouji21/shisan -- --help
```

For NixOS or nix-darwin, add the flake as an input and its package to your configuration, as the [README](../README.md#declarative-nix) shows. Home Manager takes the same package in `home.packages`.

The flake covers macOS on ARM64 and Linux on ARM64 and x86-64. Its package brings everything except the CA bundle.
