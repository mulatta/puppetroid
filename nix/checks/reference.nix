{
  runCommand,
  pages,
}:
runCommand "reference" { } ''
  if ! diff -ru ${../../docs/reference} ${pages}; then
    {
      echo
      echo "docs/reference is not what the generator writes from the public"
      echo "contracts and the options of the module. Run 'nix run .#reference'"
      echo "at the root of the repository, and commit what it changes."
    } >&2
    exit 1
  fi
  touch $out
''
