{
  lib,
  python3,
  makeWrapper,
  runCommand,
  puppetroid-adapter,
}:
runCommand "puppetroid-kakaotalk-${puppetroid-adapter.version}"
  {
    nativeBuildInputs = [ makeWrapper ];
    meta = {
      mainProgram = "puppetroid-kakaotalk";
      license = lib.licenses.agpl3Plus;
    };
  }
  ''
    makeWrapper ${
      python3.withPackages (_: [ puppetroid-adapter ])
    }/bin/python3 $out/bin/puppetroid-kakaotalk \
      --add-flags "-I -m puppetroid.adapter.kakaotalk"
  ''
