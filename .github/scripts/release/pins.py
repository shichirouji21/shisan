"""Every input of the portable build from outside this repository, by checksum or digest.

The Haskell packages are in packages.lock.tsv. Alpine's packages are the exception: Alpine keeps only the current
build of a package, so build.py records what it installed, and inventory.py refuses versions that were not read."""

GHC_VERSION = "9.10.3"
CABAL_VERSION = "3.16.1.0"
_GHC = "https://downloads.haskell.org/ghc/9.10.3/"
_CABAL = "https://downloads.haskell.org/~cabal/cabal-install-3.16.1.0/"

# Official binary distributions; the checksums are those of upstream's SHA256SUMS.
GHC = {
    "macos-arm64": (_GHC + "ghc-9.10.3-aarch64-apple-darwin.tar.xz", "9f50ddd87be5cb994c719402778d6c7fdd341934fd4fbc0fcc3ecb40d49f860c"),
    "linux-arm64": (_GHC + "ghc-9.10.3-aarch64-alpine3_18-linux.tar.xz", "4866d3b241c59860f2f6eaa2a5e96632113e57100b911ff8aa936665cc0045fe"),
    "linux-x64": (_GHC + "ghc-9.10.3-x86_64-alpine3_18-linux.tar.xz", "0253c087da23aabfb6521e741cd3a35d3fcde201d74e34cd293b2bbde722432d"),
}
CABAL = {
    "macos-arm64": (_CABAL + "cabal-install-3.16.1.0-aarch64-darwin.tar.xz", "e02f4561fbce72b198a3c6c81b9f211f9c7cbf40c073f8f2ee59f835dd1dd502"),
    "linux-arm64": (_CABAL + "cabal-install-3.16.1.0-aarch64-linux-alpine3_22.tar.xz", "9a49d42a0d4962c960feab3ec2bcf6956bcc4ef04699237e4c0ab50037341f68"),
    "linux-x64": (_CABAL + "cabal-install-3.16.1.0-x86_64-linux-alpine3_12.tar.xz", "5ebe58932e7856dd08e5617414597c5d07799d72796faf24d23f2355ca37b3df"),
}

# Where the licences of GHC's libraries were taken from (ghc_texts.py); no build fetches it.
GHC_SOURCE = (_GHC + "ghc-9.10.3-src.tar.xz", "d266864b9e0b7b741abe8c9d6a790d7c01c21cf43a1419839119255878ebc59a")

# GHC's own libraries that the program depends on, its runtime system among them, with the checksum of the licence that
# each has in GHC's source. The texts are in licences/ghc/.
GHC_LIBRARIES = {
    "array-0.5.8.0": "87ededd935c29e5b06e2a42de021a11c753cbbb4be331992a2ffbef1281b03ef",
    "base-4.20.2.0": "768c070bd0b7d820d169ee8153d5487acfc262cbbc10dfce18d05c0bb2d2800d",
    "binary-0.8.9.3": "b0400f7ccef7de35184d413828dabcd15e6970b11972d11c6100f869f6de1831",
    "bytestring-0.12.2.0": "236de8169415cc6e1fd5fbb96035dd36dacc6444e8a600575566753cda4cbf7d",
    "containers-0.7": "7904b49880da042ab0e3125ef4da8ba2322b7b5e13de13bc6a322e5e2670bc5c",
    "deepseq-1.5.0.0": "bb015371a164f83d605ffefa79007f0cf42b8984d4e80cc6f11bdc14d60c8ea3",
    "directory-1.3.8.5": "e06262d9e31494d84bb3a2f3ef5805502deb7568cea6e677a81a28b69153f557",
    "exceptions-0.10.9": "09baf819c095749d4f8563600b5ffca346ed1124a2d964dc2085515627029091",
    "filepath-1.5.4.0": "ab5d673bec862e824a264b00113a4ba4fe3edfd303fa7175da85d4e1c7e595cd",
    "ghc-bignum-1.3": "e06de4065c35a04115f989bd4922ae9446a68c6cbd7f21a8c9703ad259e374ac",
    "ghc-boot-th-9.10.3": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "ghc-internal-9.1003.0": "768c070bd0b7d820d169ee8153d5487acfc262cbbc10dfce18d05c0bb2d2800d",
    "ghc-prim-0.12.0": "e17dc2656f2bdc4b5715a6a35fa4cdfa403b0e95a8d63e97366818e067fe6f6e",
    "integer-gmp-1.1": "dc0c6562d468ad57a2cd27a19e139da9cdd84eb41439a110817b815dcdbcedf3",
    "mtl-2.3.1": "7904b49880da042ab0e3125ef4da8ba2322b7b5e13de13bc6a322e5e2670bc5c",
    "os-string-2.0.7": "ab5d673bec862e824a264b00113a4ba4fe3edfd303fa7175da85d4e1c7e595cd",
    "parsec-3.1.18.0": "eae9baac9236cb84023f659665e9af6993de24d715350d2300a3c73d784a4252",
    "pretty-1.1.3.6": "43ea4e43d7fa62834449ab5ba5a8dd07cd86ceea5cfafe385f3e236c88b493b4",
    "process-1.6.26.1": "9297dea19dc57cb380328b8b9311352c9a73f9d2d81863dff454de55b85c0f20",
    "rts-1.0.2": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "stm-2.5.3.1": "3c1256f4dcca630614312dca24be15db94a7cfdaf4584b4a90d6f4dbf3db2c23",
    "template-haskell-2.22.0.0": "29a12cdf7350473abfa64d71beb390216c6ad7827843726c9c3a7afab912be72",
    "text-2.1.3": "cf522e3d53b8d1768695fe5b66438baf4514fcd64b7a95739960f2f5b50c6ee8",
    "time-1.12.2": "7308114bd92aee5b33c1ff98e804a6f72ad2b90917bf06ed0b88ec278d07076b",
    "transformers-0.6.1.1": "7904b49880da042ab0e3125ef4da8ba2322b7b5e13de13bc6a322e5e2670bc5c",
    "unix-2.8.7.0": "3c1256f4dcca630614312dca24be15db94a7cfdaf4584b4a90d6f4dbf3db2c23",
}
# The licence that each declares in its package description in that source, in its own words. Written by ghc_texts.py.
GHC_DECLARED = {
    "array-0.5.8.0": "BSD3",
    "base-4.20.2.0": "BSD-3-Clause",
    "binary-0.8.9.3": "BSD-3-Clause",
    "bytestring-0.12.2.0": "BSD-3-Clause",
    "containers-0.7": "BSD3",
    "deepseq-1.5.0.0": "BSD3",
    "directory-1.3.8.5": "BSD-3-Clause",
    "exceptions-0.10.9": "BSD3",
    "filepath-1.5.4.0": "BSD-3-Clause",
    "ghc-bignum-1.3": "BSD3",
    "ghc-boot-th-9.10.3": "BSD3",
    "ghc-internal-9.1003.0": "BSD-3-Clause",
    "ghc-prim-0.12.0": "BSD-3-Clause",
    "integer-gmp-1.1": "BSD3",
    "mtl-2.3.1": "BSD-3-Clause",
    "os-string-2.0.7": "BSD-3-Clause",
    "parsec-3.1.18.0": "BSD2",
    "pretty-1.1.3.6": "BSD3",
    "process-1.6.26.1": "BSD-3-Clause",
    "rts-1.0.2": "BSD-3-Clause",
    "stm-2.5.3.1": "BSD3",
    "template-haskell-2.22.0.0": "BSD3",
    "text-2.1.3": "BSD-2-Clause",
    "time-1.12.2": "BSD-2-Clause",
    "transformers-0.6.1.1": "BSD3",
    "unix-2.8.7.0": "BSD3",
}

# GMP, linked into the program on every target and shipped as source (LGPL).
GMP_VERSION = "6.3.0"
GMP_SOURCE = "gmp-6.3.0.tar.xz"
GMP_SHA256 = "a3c2b80201b89e68616f4ad30bc66aee4927c3ce50e33929ca819d5c43538898"
# Two mirrors of GNU, run by different people, then the two origins. The checksum decides, whoever answers.
GMP_URLS = ("https://mirrors.kernel.org/gnu/gmp/gmp-6.3.0.tar.xz", "https://mirrors.ocf.berkeley.edu/gnu/gmp/gmp-6.3.0.tar.xz",
            "https://ftp.gnu.org/gnu/gmp/gmp-6.3.0.tar.xz", "https://gmplib.org/download/gmp/gmp-6.3.0.tar.xz")

# licences/public-suffix-list.dat: Mozilla's list at revision 62342530f301 of mozilla-central. It has every entry of the
# data in http-client-0.7.19, and four more, below amazonaws.com, that the generator of that data left out.
SUFFIX_LIST_SHA256 = "73e0d2ed3d43a67984a5a2d36281be2331cd2ecd62dcc1acd12e1f9fea1f4876"

# The oldest macOS that the executables declare.
MACOS_MINIMUM = "12.0"

# Linux builds run in this image; its C library is linked in.
ALPINE_IMAGE = "docker.io/library/alpine:3.23@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2"
ALPINE_PACKAGES = ("bash", "binutils", "file", "g++", "gcc", "gmp", "libffi-dev", "m4", "make", "musl-dev", "ncurses-dev", "perl", "python3", "xz")
# The versions whose licences were read (upstream's part of Alpine's version).
ALPINE_REVIEWED = {"musl": "1.2.5", "gcc": "15.2.0"}


def hackage_urls(name, version, revision):
    base = "https://hackage.haskell.org/package/%s-%s/" % (name, version)
    return (base + "%s-%s.tar.gz" % (name, version),), (base + "revision/%d.cabal" % revision,)


# The client that the verification of a published release installs with. Not shipped.
MISE_VERSION = "2026.12.16"
# How old a release has to be before a command without a version gets it. mise names it only when it refuses ("24h").
MISE_AGE_HOURS = 24
_MISE = "https://github.com/jdx/mise/releases/download/v2026.12.16/mise-v2026.12.16-"
MISE = {
    "macos-arm64": (_MISE + "macos-arm64", "a1dfc4c8035be4b7d49f7c059cc5a665c218076b190fd05bec1965667d598eea"),
    "linux-arm64": (_MISE + "linux-arm64-musl", "248ff967c1ef1a96ea69fe4aa94c138c5b86fa00ac3c2feae7774fb1f4cc079e"),
    "linux-x64": (_MISE + "linux-x64-musl", "a2d7f681e9e704a519f2e95f61f9602cc7977b33c58411667575e3974981debf"),
}
