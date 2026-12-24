# Portable release archives

How the archives of a release are made, what the checks show, and how to change an input. How a release is done with them, step by step, is in [the release procedure](../../../docs/releasing.md).

| Archive | Runner | Program |
|---|---|---|
| `shisan-vX.Y.Z-macos-arm64.tar.gz` | `macos-15` | links libraries of macOS only |
| `shisan-vX.Y.Z-linux-arm64.tar.gz` | `ubuntu-24.04-arm` | static, against musl |
| `shisan-vX.Y.Z-linux-x64.tar.gz` | `ubuntu-24.04` | static, against musl |

`SHA256SUMS` covers them. The list of targets is `TARGETS` in `common.py` and nowhere else: the receipts, the collection, the attachment and the public verification take it from there, and a test holds the matrices of the workflow against it. [The installation guide](../../../docs/installation.md#what-an-archive-holds) shows what is in an archive.

## How they are built, and why this way

- **One route for all targets.** GHC and cabal-install are the official binary distributions, by checksum. A program built by Nix does not run without its store.
- **The Haskell packages are a locked set of sources** (`packages.lock.tsv`): the packages of the program and its tests, the generators `alex`, `happy` and `hsc2hs`, whose output is compiled in, and the C sources of zlib. They are [those of the pinned nixpkgs](#the-lock-and-nixpkgs). Everything is fetched first, each file at most three times from an address. The build then runs without a network, and cabal's plan must be exactly the lock. Hackage's index is not used. `cabal.project` is for development and not read.
- **GMP is built from its source and linked statically**, for any CPU of the architecture. GHC's distribution for macOS has a GMP of its own inside `ghc-bignum`, and the linker takes that one whatever else it is given, so `build.py` removes it from its private copy of GHC. Upstream has a GHC without GMP for one of the three targets only. The source comes from the first of four addresses that has the pinned bytes; the two mirrors are asked before the origins, which some hosted runners cannot reach.
- **No certificates.** The program reads the system's, as `certificateFiles` in `src/Shisan/Http.hs` says.
- **No path of the build is in the program.** Cabal writes six installation directories into the module `Paths_shisan`, below the value of `CABAL_DIR`. The build gives it a name that exists nowhere, `/shisan`, and configures cabal's real directories one by one. So the program holds `/shisan/bin`, `/shisan/etc` and four like them, and never opens one: `src/Shisan/Version.hs` is the only module that imports `Paths_shisan`, and it imports `version` alone. The functions that return the directories are linked with it and called by nobody. The build's own directory still has an effect on Linux, where every package is configured with the path of GMP in it: cabal makes the packages' identifiers from their configuration, and with other identifiers the linked program has other bytes. So `WORK` in `build.py` is a fixed name, and another one gives another program.

### The lock and nixpkgs

The release and the Nix package are to be the same program from the same sources. `nixpkgs.json` records what the pinned nixpkgs has: version, source checksum and metadata revision of every package in the lock, generators included, and the versions of GHC, GMP and zlib. This lists every difference, and fails when one has no reason in `lock.py`:

```sh
python3 .github/scripts/release/lock.py compare
```

There are seven, all in the metadata: the lock takes a newer revision of the package description from Hackage. Such a revision changes version bounds and no code.

One thing differs in kind. The Nix package loads zlib from nixpkgs, which an archive cannot. The release compiles the C sources in the package `zlib-clib`, whose version is that of the zlib inside: 1.3.2 in both, with the same C files as zlib's own release. GMP is 6.3.0 in both.

The self-tests run the same comparison, and refuse a `flake.lock` that pins another nixpkgs than the record is of.

## Whose code is inside

A project's code is inside the program when it is linked, when it is compiled into a library from another project's files, or when it is generated from another project's descriptions or data. `COMPONENTS.tsv` and `NOTICE.md` in each archive list these projects. They rest on three observations (`inventory.py`):

1. **What was linked.** Every object in the linker's map must have a known owner, or the build ends.
2. **What it came from.** Every package that the program depends on in cabal's plan is listed, linked or not, because GHC copies code of one package into another without a trace in the map. The plan must agree with the lock (`program` or `build`) and with `GHC_LIBRARIES` in `pins.py`.
3. **What was read.** `WORKS` lists code and data of other projects inside those packages, with their own terms, and every archive has their texts. `STATED` lists origins that a project names without other terms than its own. Both come from reading, in December 2026, every comment in the sources of the locked packages, of GHC's runtime system and of its libraries that speaks of an origin, a licence or a holder. `REVIEWED` ties the lists to the lock that was read: another lock ends the build until it was read as well.

The column `licence` of the table has the name that each project declares: a package in its package description, GHC's libraries in those of GHC's source (`GHC_DECLARED` in `pins.py`). Where the name and the shipped text differ, the text decides. `forms.py` holds every name against the conditions in the text beside it. It shares nothing with the code that writes the table, and it has GHC's names written down a second time. These differences were read and are upstream's:

| Component | Declared | Its text |
|---|---|---|
| bifunctors, comonad, distributive, half, zlib, publicsuffixlist | BSD3 | has two conditions and none about endorsement |
| time | BSD-2-Clause | asks for the notice in source code and forbids endorsement, and says nothing of binary form |

Another difference ends the build, and so does one of these when it is gone.

These findings are easy to miss:

- GHC's binary distribution has the compiler's own licence in the place of each library's. The licences here come from GHC's source (`ghc_texts.py`).
- The package http-client contains data generated from Mozilla's Public Suffix List, which is under the MPL 2.0. The archive has the list itself. The revision was found by comparing the data with the revisions of early 2015: this one has all of its 7,330 entries, and four more below `amazonaws.com`.
- Four works come with a name of their licence or an address, and without its text: Decaf in crypton, the UTF-8 decoder of Björn Höhrmann in streaming-commons, and parts of th-desugar in th-abstraction and of file-embed in th-compat. The texts here come from those projects. A search by lines did not find these places, because the words and the name stood on different lines. The search has to go by whole comments.

Where this ends: code that was copied without a word about it is not found. Code from a project that has a row of its own is not listed again. Nor is code that these three systems do not compile, such as the FreeBSD files in unix-time, which are for Windows. Snippets whose source is a public answer or an encyclopedia are not listed, nor are headers that are merely included. Alpine's packages have no pin, because Alpine keeps only the current build of each; the build ends when its musl or GCC is not of the version whose licence was read. The files `NOTICES-IN-SOURCE.txt` are made by a search and claim no completeness. All of this is an engineering reading of the licences and not legal advice.

GMP is under the LGPL, which lets a user change it and link the program again. Each archive has its source, the source of everything else that is linked from source, these scripts, and `RELINKING.md`, which says how. Every build shows that it works: it links the program a second time with a GMP that announces itself, and runs it.

## What is checked

`check.py` unpacks the finished archive into a new place and checks only what came out of it:

| Check | What it shows |
|---|---|
| `archive.py` | only plain files and directories, no name that leaves the directory or meets another one, an unbroken archive with nothing behind its end |
| `verify.py` | exactly the expected files, directories and modes; a program for this system and CPU; on Linux no loader and no library, on macOS only named system libraries, macOS 12, no code left to be found at run time, a signature that fits; [no place of a build machine](#places-of-a-build-machine) in the program; every source against its pin or commit; every notice made again from those sources and compared byte for byte; the notices that are written down in `REQUIRED`, whatever the first comparison says; and every licence name against its text (`forms.py`) |
| `controls.py` | faults planted in copies of the real archive, its files and its inventory, each refused for its own reason |
| `runtime.py` | without a network: versions, help and errors, by a path, through a link and moved; which certificates are used; the tests of the executable from this repository, and that they fail for a stand-in |
| the whole test suite | the program's own tests, built from the locked packages, on this target |
| `live.py` | with the network: the program contacts nobody without certificates, does not accept a provider under another CA, and gets an answer from each of its nine hosts |

Every program runs in an environment made from nothing. On Linux the archive runs in Alpine 3.23, Debian 10 and Ubuntu 16.04 without a network, and on the runner itself for the live checks.

The live checks make four runs with the untouched `config.example.toml` or one coin entered by hand, at least five seconds apart. They judge the program's own words. When the program does not reach a host, `curl` asks that host once. If `curl` reaches it, the program has a defect. If not, or if the host was too slow, the check is unusable. Both fail the job, and the evidence in `live.json` says which it was. The checks say nothing about whether figures are right.

"No code left to be found at run time" is there because GHC links programs on macOS so that a missing library does not stop the linker. Such a program starts and prints its version, and ends when it needs the library.

### Places of a build machine

No program and no record of a build may name a place of the machine that built it. Two searches look for that:

1. `ROOTS` in `verify.py` lists where the builds run and keep their tools: the build's own directory, homes, temporary directories, compilers, package managers and the directories of hosted runners. None of these roots may occur, whatever stands before it: a flag, a colon, an address. The search has no exceptions. The build's own directory therefore has a name that occurs in nothing else.
2. Every absolute path of two parts or more has to be one of `KNOWN`, the paths that were read in the programs of all three targets. This finds places that nobody thought of. It does not see a path that is glued to a letter or to another path, or one whose first part is a single letter.

Two things hold the list of roots. Every build records the places that it really used, by name, each with what it links to: its own directories, the compiler and the SDK, and the side that started it. The check ends when a kind of place is missing from that record (`RECORDED`) or when the search would miss a place, and the receipt names the places that were held against it. And the controls plant paths from a list of real places that is written down apart from the roots, `BUILT_AT` in `controls.py`.

Not searched for are `/bin`, `/sbin`, `/usr/sbin`, `/usr/lib`, and `/tmp`, `/private/tmp` and `/var/tmp` by themselves. Every machine of a system has them, so they say nothing about the one that built. A file below `/tmp` is found. In the record of a build only a home or a temporary directory may be such a place (`ORDINARY`). A compiler or a checkout there ends the check, because the search would miss it.

The other files of an archive follow from their sources alone. Every check makes them again and compares, and the collection does so on another machine.

### The test suite

The receipts of all targets have to name the same tests, at least 250 of them, each once. The number only tells a whole suite from a part of it. It does not show that these are the right tests: a suite that lost some on every target would pass. That is the comparison with the Nix build, by name. It is not part of the workflow, and the person who prepares a release makes it from `tests.txt` in the evidence:

```sh
nix develop -c cabal run -v0 --offline shisan-test -- --list-tests | LC_ALL=C sort | diff - <(LC_ALL=C sort tests.txt)
```

### Receipts

A check uses more than the archive: the linker's map, cabal's plan, the test program and the relinked program lie in the directory of the build. The record of that build, `build-info.json`, has the checksum of each. `check.py` goes on only when the record names the program and the source that it unpacked, this target, the pinned GMP and a build without a network, and when every file that it uses is the recorded one. It starts without a receipt beside the archive and with an empty directory for the evidence. So nothing that an earlier run left can stand in for a result.

The receipt of an archive has its checksum, that of every file in it, the commits, the tools, the run and attempt, and the name of every check that ran. `collect.py` takes the receipts of all targets of one attempt or none. It asks each for every check that belongs to its target, asks all for the same tests, and makes the static checks again.

`compare.py` compares a release with the runs that were tested before, file by file. It also takes the record of the run that built the release, and refuses that run as its own witness. Two clean builds of a commit gave the same program where this was tried, but the same commit is no proof: a program that nobody tested stops the release. An archive holds the scripts that made it. When they are corrected after the tag, the record of the candidate no longer fits, and the tag needs [a new tested record](../../../docs/releasing.md#a-new-tested-record).

After a publication `published.py` installs by the documented commands. It compares what was downloaded with the kept checksums before it unpacks anything, and what was installed with the archive before it runs anything. The record, `public.json`, has an entry for each way of installing, also for one that failed: what mise or the guide selected, which system and CPU the installed program is for, and its checksum. A route passes only when these are those of the archive. One that could not be tried says why. A run that was cancelled may leave no record, and then nothing was verified. No file is left out of the comparison: mise keeps its own note beside the directory of a version, not in it.

`github.py attach` writes each file once. When an error ends it, it says which writes it began, and then what the draft holds. A signal that reaches the process does the same. A job that is cancelled, runs out of time or loses its runner may say nothing, because GitHub signals the shell of the step and not the Python program below it. Until such a job has ended, it can also go on writing. [The release procedure](../../../docs/releasing.md#when-a-step-fails) has the command that shows the draft.

`selftest.py` tests the scripts themselves, against stand-ins for GitHub, Docker, mise and the program where they use them. One of the tests walks [the release procedure](../../../docs/releasing.md) with the commands of that page, each in a new shell, through the ordinary way and through every way on after a failure. It runs first in every run.

## Files

| File | What it does |
|---|---|
| `preflight.py` | decides what a run is for; checks versions, notes and documented commands |
| `common.py` | the targets; checksums, commands, downloads |
| `pins.py`, `packages.lock.tsv` | every input from outside |
| `lock.py` | reads the lock, writes cabal's project, compares the plan, compares with nixpkgs |
| `nixpkgs.nix`, `nixpkgs.json` | what the pinned nixpkgs has of the packages in the lock |
| `build.py` | fetches the inputs; builds the program and the tests |
| `inventory.py`, `ghc_texts.py`, `licences/` | whose code is inside; notices |
| `forms.py` | holds the licence names in the table against the texts |
| `package.py`, `RELINKING.md` | puts the archive together |
| `archive.py`, `binary.py`, `verify.py`, `controls.py`, `runtime.py`, `live.py`, `check.py` | the checks above |
| `other-ca.pem` | a CA that signed nothing, for the checks of trust; its key does not exist any more |
| `collect.py`, `compare.py` | the files of a release; the comparison with the tested archives |
| `github.py` | reads a release and fills an empty draft |
| `published.py`, `documented.py` | installs a public release by the documented commands and checks it |

## Building one locally

On a Mac with Apple Silicon, or on Linux with Docker. The checkout has to be clean:

```sh
SHA=$(git rev-parse HEAD)
OUT=$(mktemp -d "${TMPDIR:-/tmp}/shisan-package.XXXXXX")
python3 .github/scripts/release/package.py --source . --source-sha "$SHA" --tooling-sha "$SHA" --tag v1.0.0 --state candidate \
  --downloads "$OUT/downloads" --build "$OUT/build" --dist "$OUT/dist"
python3 .github/scripts/release/check.py --archive "$OUT"/dist/*.tar.gz --source . --source-sha "$SHA" --tooling-sha "$SHA" --tag v1.0.0 --state candidate \
  --build "$OUT/build" --evidence "$OUT/evidence" --run '{"repository": "local", "run": 1, "attempt": 1, "mode": "build"}'
```

The last command asks the providers. With `--no-live` it does not, and writes no receipt. For another check of the same archive, name another directory for the evidence and move the receipt away first.

A failed build on a Mac leaves `/private/tmp/shisan-release-build` behind for reading, and the next one refuses to start while it is there. Remove it yourself when you have read it. On Linux the containers and the image of a build are removed in every case.

## Changing an input

- **A pin:** change its lines in `pins.py`. For a new GHC, run `ghc_texts.py` on its source, and read `BIGNUM_OWN` in `build.py` and the entries of `WORKS` and `STATED` that name GHC again.
- **nixpkgs:** when `flake.lock` changes, write the record again and bring the lock to its versions:

  ```sh
  cd .github/scripts/release
  nix eval --json --impure --file nixpkgs.nix | python3 -m json.tool --sort-keys > nixpkgs.json
  python3 lock.py compare
  ```

- **The Haskell packages:** let cabal resolve the new versions against Hackage with the pinned GHC and `zlib +bundled-c-zlib`, then write the lock from its plan and index:

  ```sh
  python3 .github/scripts/release/lock.py update dist/cache/plan.json 01-index.tar packages/hackage.haskell.org > packages.lock.tsv
  ```

  Read the sources of what changed for works of other projects, bring `WORKS` and `STATED` up to date, and only then set `REVIEWED` to the checksum of the new lock.
