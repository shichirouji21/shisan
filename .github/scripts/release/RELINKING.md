# Relinking Shisan with a modified GMP

`bin/shisan` contains the GNU Multiple Precision Arithmetic Library (GMP) @GMP_VERSION@, linked statically. GMP is free
software under the GNU LGPL, version 3 or later, or the GNU GPL, version 2 or later. You may change it and use the
program with your version. This directory has what that takes:

| File | What it is |
| --- | --- |
| `gmp/` | the licences of GMP |
| `sources/@GMP_SOURCE@` | the source of GMP that was linked, unchanged from its release |
| `sources/shisan-source.tar` | the source of Shisan |
| `sources/packages/` | the source of every Haskell package that the program and its tests are built from |
| `sources/release-scripts.tar` | the scripts that built this archive |

The build also needs GHC @GHC_VERSION@ and cabal-install @CABAL_VERSION@. The scripts fetch the official distributions
and check them against the checksums in `pins.py`. Everything else comes from this archive.

GHC's distribution for macOS brings its own copy of GMP. The scripts remove it from their private copy of GHC, so the
program can only get the GMP that you give them.

The build is for the CPU that it runs on, so use a computer of the kind that the archive is for.

## macOS

You need Apple's command line tools and Python 3.9 or later. Run this in the directory of this file:

```bash
mkdir ~/shisan-relink
cp -R sources ~/shisan-relink/downloads
cd ~/shisan-relink
tar -xf downloads/release-scripts.tar
tar -xJf downloads/@GMP_SOURCE@
```

Change what you like in `@GMP_DIRECTORY@/`, then build with it:

```bash
COPYFILE_DISABLE=1 tar -cJf modified-gmp.tar.xz @GMP_DIRECTORY@
python3 release/build.py acquire --downloads downloads
python3 release/build.py build --downloads downloads --source downloads/shisan-source.tar \
  --gmp modified-gmp.tar.xz --out out
```

## Linux

The program is linked against the C library of Alpine Linux, so the build runs in Alpine. With Docker, prepare and
change the source as above, then:

```bash
tar -cJf modified-gmp.tar.xz @GMP_DIRECTORY@
docker run --rm -v "$PWD:/relink" -w /relink @ALPINE_IMAGE@ sh -euc '
  apk add --no-cache curl @ALPINE_PACKAGES@
  python3 release/build.py acquire --downloads downloads
  python3 release/build.py build --downloads downloads --source downloads/shisan-source.tar \
    --gmp modified-gmp.tar.xz --out out'
```

## Using the result

On macOS the build keeps its work directory. A second build refuses to start while it is there, and names it: remove it
then.

`out/shisan` is the relinked program. Put it in the place of `bin/shisan` in your copy of the archive; nothing checks or
refuses a changed program. On macOS the build signs it ad hoc, which needs no account or key.
