#!/usr/bin/env bash
set -euo pipefail
manifest=$1 target=$2 vendored=$3 licenses=$4
linked=$(cargo tree --offline --locked --manifest-path "$manifest" \
	--edges normal,no-proc-macro --target "$target" --prefix none --no-dedupe \
	--format '{p}' | sort -u)
while read -r crate version from; do
	[[ $from == *"$PWD"* ]] && continue
	name=$crate-${version#v}
	mapfile -t files < <(find "$vendored/$name" -type f -printf '%P\n' | grep -iE \
		'(^|/)(licen[cs]e|copying|copyright|unlicense|notice)[^/]*$')
	if ((${#files[@]} == 0)); then
		echo "$crate $version is linked and has no licence file in $vendored" >&2
		exit 1
	fi
	for file in "${files[@]}"; do
		install -Dm444 "$vendored/$name/$file" "$licenses/$name/$file"
	done
done <<<"$linked"
