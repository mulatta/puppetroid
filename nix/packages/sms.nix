{
  lib,
  python3,
  makeWrapper,
  runCommand,
  puppetroid-adapter,
}:
runCommand "puppetroid-sms-${puppetroid-adapter.version}"
  {
    nativeBuildInputs = [ makeWrapper ];
    meta = {
      mainProgram = "puppetroid-sms";
      license = lib.licenses.agpl3Plus;
    };
  }
  ''
    makeWrapper ${
      python3.withPackages (_: [ puppetroid-adapter ])
    }/bin/python3 $out/bin/puppetroid-sms \
      --add-flags "-I -m puppetroid.adapter.chat.sms"
  ''
