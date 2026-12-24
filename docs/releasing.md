# Releasing

How a maintainer turns an accepted commit into a published release with its archives. How the archives are built and checked is in [the packaging notes](../.github/scripts/release/README.md).

Nothing is public until step 7. Until then every step can be stopped, and [when a step fails](#when-a-step-fails) says how to go on. After it the files of the release are final: nothing is replaced or removed.

None of these states implies the next: the candidate has passed, the commit is on `main` at GitHub, the tag exists, the release is published, the public downloads are verified.

## Before

- **The version is declared.** In the code it is only in `shisan.cabal`. The badge in the README, the heading in `CHANGELOG.md`, the commands in [Installation](installation.md) and three tests repeat it, and the release workflow compares them before it builds anything.
- **The pull request is accepted, and its release run is green.** The run built and checked the archives from the head commit of the pull request, without a tag.
- **Its tests are those of the Nix build.** The run shows that all three systems ran the same tests, but not that none is missing. So the person who prepares the release compares the names of the tests with those of the Nix build, once, at the commit of that run. The names are in `tests.txt` in the run's artifact `evidence-macos-arm64-1`, where the last number is the attempt, and the command is in [the packaging notes](../.github/scripts/release/README.md#the-test-suite). It prints nothing when they are the same.
- **`main` at GitHub is exactly that commit.** The archives, receipts and reviews belong to its full number, so `main` has to reach it by a fast-forward. The three merge buttons of GitHub make another commit: do not use them for the last pull request before a release. `git push origin COMMIT:refs/heads/main` from a clone does it, if nobody has moved `main` since.
- **The live check of the figures is done.** The release workflow shows that the program reaches its sources. Whether its figures are right is what the comparison in the [maintainer guide](maintainer.md#live-checks) shows. The person who releases is responsible for it, with a program built from this commit. Do it again if a provider or a protocol has changed since.

You need `git`, `python3`, and `gh` signed in as someone who may write to the repository. The commands were tried with `gh` 2.108.0, in bash and zsh. Run them in this order. Go on only when a command ends without an error and says what is described here.

## 1. Check the commit

```sh
REPO=shichirouji21/shisan
WORK=$HOME/shisan-release
mkdir "$WORK" && git clone "https://github.com/$REPO.git" "$WORK/source" && cd "$WORK/source"
```

```sh
COMMIT=$(git rev-parse HEAD)
TOOLING=$COMMIT
VERSION=$(sed -n 's/^version: *//p' shisan.cabal)
TAG=v$VERSION
python3 .github/scripts/release/preflight.py source . "$TAG" && echo "$COMMIT"
git ls-remote --tags origin && gh release list -R "$REPO"
```

Compare all 40 digits of the commit with the accepted one. The last line prints the existing tags and releases: `$TAG` must not be among them.

`TOOLING` is the commit whose scripts and workflow run. It is the commit of the release, unless `main` has moved later.

Save these values. Each later step adds its own to the same file:

```sh
cat > "$WORK/values" << END
REPO="$REPO"
WORK="$WORK"
COMMIT="$COMMIT"
TOOLING="$TOOLING"
VERSION="$VERSION"
TAG="$TAG"
END
```

You can go on in another shell after any step. Read the values there and go back to the clone. If you gave `WORK` another value, read the file in that directory:

```sh
. "$HOME/shisan-release/values" && cd "$WORK/source"
```

## 2. Get the record of the tested candidate

```sh
gh run list -R "$REPO" --workflow release-binaries.yml --commit "$COMMIT" --json databaseId,displayTitle,attempt,event,conclusion
CANDIDATE=$(gh run list -R "$REPO" --workflow release-binaries.yml --commit "$COMMIT" --status success --json databaseId,displayTitle --jq '[.[] | select(.displayTitle | test("^(candidate|build)( |$)"))][0].databaseId')
ATTEMPT=$(gh run view "$CANDIDATE" -R "$REPO" --json attempt --jq .attempt)
gh run download "$CANDIDATE" -R "$REPO" -n "collection-$ATTEMPT" -D "$WORK/candidate"
```

The second command takes the newest successful run that only built. A run that filled a draft or verified a release is no candidate.

`collection.json` holds the receipts: the checksum of every file in each tested archive, and every check that ran. GitHub keeps it for 90 days. If it is gone:

- *There is a copy, kept with the handoff.* Save it as `$WORK/candidate/collection.json`. Step 6 reads it there.
- *There is none, and the tag does not exist yet.* Start a new candidate run, and when it has succeeded, run the commands above again:

  ```sh
  gh workflow run release-binaries.yml -R "$REPO" --ref main -f action=build -f expected_source_sha="$COMMIT" -f expected_tooling_sha="$TOOLING"
  ```

  The run refuses to build when `main` is no longer the commit of the release. Then start the release again with the new commit.
- *There is none, and the tag exists.* Make [a new tested record](#a-new-tested-record).

## 3. Tag the commit

```sh
git tag -a "$TAG" -m "Shisan $VERSION" "$COMMIT"
git push origin "refs/tags/$TAG"
```

```sh
GH_TOKEN=$(gh auth token) python3 .github/scripts/release/github.py commit --repo "$REPO" --tag "$TAG"
```

The last command asks GitHub and prints the commit again.

## 4. Create the empty draft

The notes are the version's section of the changelog.

```sh
git show "${COMMIT}:CHANGELOG.md" | awk -v v="## $VERSION" '$0 == v { on = 1; next } /^## / { on = 0 } on' > "$WORK/notes.md"
test -s "$WORK/notes.md" && cat "$WORK/notes.md"
gh release create "$TAG" -R "$REPO" --draft --verify-tag --title "Shisan $VERSION" --notes-file "$WORK/notes.md"
```

GitHub lists a new draft only after some seconds. This prints its number and saves it:

```sh
RELEASE=$(GH_TOKEN=$(gh auth token) python3 .github/scripts/release/github.py draft --repo "$REPO" --tag "$TAG" --commit "$COMMIT") && echo "RELEASE=$RELEASE" | tee -a "$WORK/values"
```

## 5. Build, check and attach

```sh
ATTACH=$(gh workflow run release-binaries.yml -R "$REPO" --ref main -f action=build-and-attach -f release_tag="$TAG" \
  -f expected_source_sha="$COMMIT" -f expected_tooling_sha="$TOOLING" | grep -oE '[0-9]+$') && echo "ATTACH=$ATTACH" | tee -a "$WORK/values"
```

This starts the run, prints its number and saves it. If it prints none, look on the Actions page of the repository whether the run has started. If it has, take the number at the end of its address, add the line `ATTACH=` with that number to the file `values`, and read the file again. Do not take the newest run of a list: it may be another one. Then wait for it:

```sh
gh run watch "$ATTACH" -R "$REPO" --exit-status
```

The run finds the empty draft, builds the archives again from the tag, checks them like a candidate, puts them and `SHA256SUMS` into the draft, downloads them again and compares. It does not publish.

## 6. Inspect the draft and keep the checksums

```sh
for old in bundle attached; do [ ! -e "$WORK/$old" ] || mv -v "$WORK/$old" "$WORK/$old-until-$(date +%Y%m%d-%H%M%S)"; done
ATTEMPT=$(gh run view "$ATTACH" -R "$REPO" --json attempt --jq .attempt)
gh run download "$ATTACH" -R "$REPO" -n "release-bundle-$ATTEMPT" -D "$WORK/bundle"
gh run download "$ATTACH" -R "$REPO" -n "collection-$ATTEMPT" -D "$WORK/attached"
MANIFEST=$(shasum -a 256 < "$WORK/bundle/SHA256SUMS" | cut -d' ' -f1) && echo "$MANIFEST"
echo "MANIFEST=$MANIFEST" >> "$WORK/values"
```

The first line does something only when you come here again after another run of step 5. It moves away what was downloaded before.

The bundle is the trusted copy: it comes from the run and not from the release. Its three archives and `SHA256SUMS` are what the release has to hold, and the checksum of `SHA256SUMS` is what the public files are measured by later. The run prints it in its summary as well. Keep the directory `$WORK` somewhere safe before you go on.

Compare the archives with the tested candidate, file by file, and then the draft with the bundle:

```sh
python3 .github/scripts/release/compare.py --tested "$WORK/candidate/collection.json" --attached "$WORK/attached/collection.json" --bundle "$WORK/bundle" --tag "$TAG"
```

```sh
GH_TOKEN=$(gh auth token) python3 .github/scripts/release/github.py inspect --repo "$REPO" --tag "$TAG" --commit "$COMMIT" --id "$RELEASE" --bundle "$WORK/bundle"
```

The first command is needed because the archives are built twice, and it refuses to compare the archives with the record of the run that built them. Only `licenses/BUILD-INFO.json` may differ, because it records its own build. The rule for the program is: equal to a tested one, otherwise stop. If the command finds another program, nobody has tested it: do not publish, and see [below](#when-a-step-fails).

Read the draft on GitHub once: title, notes and files.

## 7. Publish

```sh
gh release edit "$TAG" -R "$REPO" --draft=false --latest
```

```sh
GH_TOKEN=$(gh auth token) python3 .github/scripts/release/github.py inspect --repo "$REPO" --tag "$TAG" --commit "$COMMIT" --id "$RELEASE" --bundle "$WORK/bundle" --published
```

## 8. Verify what is public

```sh
VERIFY=$(gh workflow run release-binaries.yml -R "$REPO" --ref main -f action=verify-published -f release_tag="$TAG" \
  -f expected_source_sha="$COMMIT" -f expected_tooling_sha="$TOOLING" -f expected_manifest_sha256="$MANIFEST" | grep -oE '[0-9]+$') && echo "VERIFY=$VERIFY" | tee -a "$WORK/values"
```

```sh
gh run watch "$VERIFY" -R "$REPO" --exit-status
```

On each system this downloads the release without credentials by the commands of [Installation](installation.md), compares it with the kept checksums, runs it, and installs it with mise, with a version and without. It builds and uploads nothing.

The run also ends green when a command could not be tried as written, so read the verdict for each system in the summary of the run:

- `PASSED`: every command ran as it is written.
- `INCOMPLETE`: the release is younger than 24 hours, so the mise command without a version does not get it yet. It finds nothing, or it installs the release before this one. The result names the time when that ends.
- a failed job: see below.

## 9. A day later: the mise command without a version

The person who released is responsible for this too. After the time that step 8 named, run step 8 again, with the same values. If `main` has moved since, [take its scripts](#take-the-scripts-of-main) first. All systems then have to say `PASSED`. Only this shows that the README's command works as a reader types it.

## When a step fails

Read the log first, and write down what failed. A failed check is looked into and not run again until it passes.

You can follow every rule here in a new shell: read the file `values` and go to the clone, as at the end of [step 1](#1-check-the-commit).

**Before the tag (steps 1 and 2).** Nothing has happened. Correct the cause in a pull request, and start again with the new commit and another directory for `WORK`.

**A push or a `gh` command ended without a clear answer.** It may have worked. Look before you repeat it: `git ls-remote --tags origin` for the tag, `gh release list -R "$REPO"` for the draft, the Actions page for a run. Save the number of a run that you find there as step 5 says.

**A run failed, and the log shows that a runner or a download host was the cause.** Run it again as a whole, once: `gh run rerun "$ATTACH" -R "$REPO"`, or with the number of the run that failed. Do not use `--failed`: the archives of a release come from one attempt, and the collection refuses anything else. If the same step fails again, stop and find out why.

**The live checks failed.** `live.json`, in the run's artifact `evidence-` of that system, says `UNUSABLE` when a host did not answer anybody, or too slowly: wait and treat it like a failed download host. It says `DEFECT` when the program is at fault.

**The draft holds part of the files, or something else than the bundle.** The run stops, says what the draft holds and repeats no write. If it was cancelled, ran out of time or lost its runner, the log may lack that. Wait until the run has ended, because until then it can still write. The first command below then shows the files. Write down the names and digests. Find out who or what changed the draft. Removing files of a release is the decision of the repository's owner, also in a draft. With that decision, look at the release once more:

```sh
gh release view "$TAG" -R "$REPO" --json isDraft,assets --jq '.isDraft, (.assets[] | "\(.digest) \(.name)")'
```

The first line has to be `true`: only then is it still a draft. If it is `false`, stop here, because the files are public and final. Otherwise empty the draft, and run step 5 again:

```sh
gh release view "$TAG" -R "$REPO" --json assets --jq '.assets[].name' | while read -r name; do
  gh release delete-asset "$TAG" "$name" -R "$REPO" --yes
done
```

**The comparison in step 6 finds a difference.** Do not publish.

- *Another program.* The most likely cause is the machine that built it. GitHub replaces its runner images, and with them Xcode, and Alpine its packages. When that happens between the candidate and the release, the same commit gives other bytes, and the rule stops you as it should. Compare the tools in the two records, from the tested candidate and from this run:

  ```sh
  for record in "$WORK/candidate/collection.json" "$WORK/attached/collection.json"; do
    python3 -c 'import json, sys; [print(target, json.dumps(receipt["tools"], sort_keys=True)) for target, receipt in sorted(json.load(open(sys.argv[1]))["receipts"].items())]' "$record"
  done
  ```

  If the tools differ, that explains it. Make [a new tested record](#a-new-tested-record), which tests the new program, and compare again. The files can stay in the draft meanwhile. If the new record has yet another program, empty the draft and run step 5 again. If the tools are the same, the build is not repeatable, and somebody has to find out why before anything is released.
- *Only `licenses/sources/release-scripts.tar`, or a receipt that does not show all checks.* The record is from before a change of the scripts. Make [a new tested record](#a-new-tested-record), and compare with that one alone.
- *Another file.* An input changed that should be fixed by the commit. Find out which.

**The workflow or its scripts have a defect.** Correct it on `main` with a reviewed pull request, and [take the scripts of `main`](#take-the-scripts-of-main).

**A run refuses to start because it has the scripts of another commit.** `main` has moved. [Take its scripts](#take-the-scripts-of-main).

**The tagged commit has a defect.** A tag is not moved. Leave the draft unpublished, and release the correction under the next version.

**The release is given up.** The README and [Installation](installation.md) say that releases from this version on carry archives, and the changelog has a section for it. Take that back with a commit on `main`. Leave the tag where it is. Whether the draft is deleted is the decision of the repository's owner; an unpublished draft harms nobody.

**Step 8 fails after the publication.** The published files stay as they are.

- If the verification itself has a defect, correct it on `main`, [take the scripts of `main`](#take-the-scripts-of-main), and run step 8 again.
- If an archive or a documented command does not work, say so at once in the release notes, the README and [Installation](installation.md): what does not work, on which system, and what to do instead. Correct it in the next version.

### Take the scripts of main

Steps 5 and 8 and a new tested record run the scripts of `main`, and `TOOLING` has to be its commit. If `main` has moved without you, read first what changed below `.github`. Then:

```sh
git fetch origin && git checkout --detach origin/main && TOOLING=$(git rev-parse HEAD) && echo "TOOLING=$TOOLING" | tee -a "$WORK/values"
```

The tag and `COMMIT` stay: the source comes from the tag, the scripts from `main`. How to go on depends on what exists:

- *No tag yet.* Start the release again with the new commit and another directory for `WORK`.
- *The tag, and nothing published.* The candidate's record no longer counts, because every archive holds the scripts that made it. Make [a new tested record](#a-new-tested-record). Then go on with step 4 if there is no draft yet, otherwise with step 5 and an empty draft.
- *The release is published.* No archive is built any more. Go on with step 8.

### A new tested record

This builds and checks the tag once more, with the scripts of `TOOLING`, and attaches nothing. The tag has to exist, and `TOOLING` has to be the commit of `main`. If `main` has moved, [take its scripts](#take-the-scripts-of-main) first.

```sh
AGAIN=$(gh workflow run release-binaries.yml -R "$REPO" --ref main -f action=build -f release_tag="$TAG" \
  -f expected_source_sha="$COMMIT" -f expected_tooling_sha="$TOOLING" | grep -oE '[0-9]+$') && echo "AGAIN=$AGAIN" | tee -a "$WORK/values"
```

```sh
gh run watch "$AGAIN" -R "$REPO" --exit-status
```

The new record takes the place of the candidate's. If there was one, it is moved aside, and the first line prints where:

```sh
[ ! -e "$WORK/candidate" ] || mv -v "$WORK/candidate" "$WORK/candidate-until-$(date +%Y%m%d-%H%M%S)"
ATTEMPT=$(gh run view "$AGAIN" -R "$REPO" --json attempt --jq .attempt)
gh run download "$AGAIN" -R "$REPO" -n "collection-$ATTEMPT" -D "$WORK/candidate"
```

Step 6 now compares with this record. If the scripts have not changed, give it the old one as well, with a second `--tested`, to see any file that changed between the two. If they have changed, leave the old one out. Either way, keep it with the handoff as evidence of what was tested before.

## Rehearsing

The whole procedure can be tried in a scratch repository. These things are different there, and nothing else:

- `REPO` is the scratch repository, and `WORK` a directory of its own.
- A direct push of the tested commit to the scratch `main` stands in for the pull request.
- If the tested candidate was built in another repository, its `collection.json` is taken from there.
- The commands in the README and in [Installation](installation.md) name the real repository. The verification puts the scratch repository in its place.
- mise's age limit may be lifted for the one command without a version: add `-f waive_age=true` to step 8. The command runs as written first. The result then says `passed, not as written`, and the verdict stays `INCOMPLETE`. The workflow refuses this in every repository that does not have `rehearsal` in its name, and in the real one however its name is written.
