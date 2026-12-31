{
  lib,
  stdenvNoCC,
  python3,
}:
stdenvNoCC.mkDerivation {
  pname = "puppetroid-call-hermes";
  version = "0.1.0";

  src = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      ../../contract/public/voice-api.json
      ../../hermes/call
      ../../hermes/puppetroid-call
      ../../tests/voice/session/voice_contract.py
    ];
  };

  doCheck = true;
  nativeCheckInputs = [
    (python3.withPackages (ps: [
      ps.aiohttp
      ps.pyyaml
    ]))
  ];
  checkPhase = ''
    runHook preCheck
    PYTHONPATH=$PWD/hermes:$PWD/tests/voice/session \
      python3 -m unittest discover -v -s hermes/call/tests
    runHook postCheck
  '';

  # The tests reach the plugin's gateway on the loopback address.
  __darwinAllowLocalNetworking = true;

  installPhase = ''
    runHook preInstall
    install -Dm444 -t $out hermes/call/*.py hermes/puppetroid-call/plugin.yaml
    runHook postInstall
  '';

  meta.license = lib.licenses.agpl3Plus;
}
