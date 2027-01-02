{
  lib,
  stdenvNoCC,
  python3,
  puppetroid-adapter,
  channel,
  manifest,
  hermes-agent ? null,
}:
stdenvNoCC.mkDerivation {
  pname = "${channel}-hermes";
  version = "0.1.0";

  src = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions (
      [
        ../../contract/public/chat-api.json
        ../../hermes/chat
        ../../hermes/puppetroid-kakaotalk
        ../../hermes/puppetroid-sms
      ]
      ++ lib.optionals (hermes-agent != null) [
        ../../contract/public/voice-api.json
        ../../hermes/call
        ../../hermes/puppetroid-call
        ../../tests/voice/session/voice_contract.py
      ]
    );
  };

  nativeCheckInputs = [
    (
      if hermes-agent == null then
        python3.withPackages (ps: [
          ps.httpx
          puppetroid-adapter
        ])
      else
        hermes-agent.pythonEnv
    )
  ];
  checkPhase = ''
    runHook preCheck
    pushd hermes/chat
    export HOME=$TMPDIR PYTHONPATH=$PWD
    export PUPPETROID_PLUGIN=${channel} PUPPETROID_PLUGIN_MANIFEST=${manifest}
    ${lib.optionalString (hermes-agent != null) ''
      PYTHONPATH+=:${hermes-agent.unwrapped}/${hermes-agent.unwrapped.python.sitePackages}
      PYTHONPATH+=:${python3.pkgs.makePythonPath [ puppetroid-adapter ]}
    ''}
    python3 -m unittest discover -v -s tests
    popd
    runHook postCheck
  '';

  # The tests reach the adapter's API on the loopback address.
  __darwinAllowLocalNetworking = true;

  installPhase = ''
    runHook preInstall
    install -Dm444 -t $out hermes/chat/*.py
    install -Dm444 ${manifest} $out/plugin.yaml
    runHook postInstall
  '';

  meta.license = lib.licenses.agpl3Plus;
}
