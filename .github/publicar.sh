#!/usr/bin/env bash
set -euo pipefail

repo="${GITHUB_REPOSITORY:?}"
scratch=$(mktemp -d -p "${RUNNER_TEMP:-/tmp}")
jq -er '.[] | [.tag, .notBefore, .commit, .bundleSha256, (.assetName // "MarginOCR.mp4"), (.assetSha256 // .videoSha256)] | @tsv' releases.json > "$scratch/plan.tsv"
now=$(date -u +%s)
git fetch --tags origin
while IFS=$'\t' read -r tag due commit source_sha asset_name asset_sha; do
    if [[ "${VERIFICAR:-false}" != true ]] && (( now < due )); then
        continue
    fi

    release=$(gh api --paginate "repos/$repo/releases?per_page=100" |
        jq -sc --arg tag "$tag" '[.[][] | select(.tag_name == $tag)] | if length == 1 then .[0] else error($tag) end')
    jq -e --arg name "$asset_name" --arg digest "sha256:$asset_sha" '
        [.assets[] | select(.name == $name and .state == "uploaded" and .digest == $digest)] | length == 1
    ' <<< "$release" >/dev/null
    if [[ $(jq -r .draft <<< "$release") == false ]]; then
        test "$(git rev-parse "refs/tags/$tag^{commit}")" = "$commit"
        continue
    fi

    if [[ "${VERIFICAR:-false}" == true ]]; then
        jq -e --arg digest "sha256:$source_sha" '
            [.assets[] | select(.name == "marginocr-source.bundle" and .state == "uploaded" and .digest == $digest)] | length == 1
        ' <<< "$release" >/dev/null
        printf '%s: digests verificados, programado para %s UTC\n' "$tag" "$(date -ud "@$due" '+%F %R')"
        continue
    fi

    if git show-ref --verify --quiet "refs/tags/$tag"; then
        test "$(git rev-parse "refs/tags/$tag^{commit}")" = "$commit"
    else
        mkdir "$scratch/$tag"
        gh release download "$tag" --repo "$repo" --pattern 'marginocr-source.bundle' --dir "$scratch/$tag"
        bundle="$scratch/$tag/marginocr-source.bundle"
        printf '%s  %s\n' "$source_sha" "$bundle" | sha256sum -c -
        git bundle verify "$bundle"
        test "$(git bundle list-heads "$bundle" "refs/tags/$tag")" = "$commit refs/tags/$tag"
        git fetch "$bundle" "refs/tags/$tag:refs/tags/$tag"
        test "$(git rev-parse "refs/tags/$tag^{commit}")" = "$commit"
        git push --atomic origin "refs/tags/$tag" "$commit:refs/heads/versiones"
    fi

    if jq -e '.assets[] | select(.name == "marginocr-source.bundle")' <<< "$release" >/dev/null; then
        gh release delete-asset "$tag" marginocr-source.bundle --repo "$repo" --yes
    fi
    gh release edit "$tag" --repo "$repo" --draft=false
    printf '%s: publicado con commit %s\n' "$tag" "$commit"
done < "$scratch/plan.tsv"
