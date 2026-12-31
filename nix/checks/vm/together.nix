{ lib }:
{
  node ? "machine",
  common ? "",
  parts,
}:
let
  indented = lib.replaceStrings [ "\n" ] [ "\n    " ];
in
''
  from concurrent.futures import ThreadPoolExecutor

  ${lib.concatStrings (
    lib.mapAttrsToList (name: scenes: ''
      def ${name}(${node}):
          ${indented (common + scenes)}
          return locals()

    '') parts
  )}
  def alone(scenes):
      start = driver.config.vms["${node}"].start_script.as_posix()
      ${node} = create_machine(start, name=scenes.__name__.replace("_", "-"))
      try:
          scenes(${node})
      finally:
          ${node}.release()


  with ThreadPoolExecutor() as pool:
      for part in [pool.submit(alone, scenes) for scenes in (${lib.concatStringsSep ", " (lib.attrNames parts)},)]:
          part.result()
''
