{
  lib,
  runCommand,
  espeak-ng,
  python3,
  sox,
  writeShellApplication,
}:
let
  python = python3.withPackages (ps: [ ps.aiohttp ]);
  lines =
    runCommand "voice-bench-lines"
      {
        nativeBuildInputs = [
          espeak-ng
          sox
        ];
      }
      ''
        mkdir $out
        espeak-ng -v ko -s 150 -w ko.wav "네 명 자리를 예약하고 싶어요."
        espeak-ng -v en-us -s 160 -w en.wav "No, for six please."
        for line in ko en; do
          sox -D $line.wav -r 16000 -b 16 $out/$line.wav
        done
      '';
  src = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      ../../contract
      ../../src/puppetroid
      ../../tests/adapter/call_service/bench.py
      ../../tests/adapter/call_service/contract.py
      ../../tests/audio_helper/clock.py
      ../../tests/credentials.py
      ../../tests/fakecompanion.py
      ../../tests/fakelink.py
      ../../tests/fakephone.py
      ../../tests/fakescreen.py
      ../../tests/fakeserver.py
      ../../tests/recorded.py
      ../../tests/test_bond.py
      ../../tests/test_call_audio.py
      ../../tests/test_call_ops.py
      ../../tests/voice/bench
    ];
  };
  path = "${src}/src:${src}/tests:${src}/tests/adapter/call_service";
in
runCommand "voice-bench"
  {
    nativeBuildInputs = [ python ];
    passthru = {
      inherit lines;
      run = writeShellApplication {
        name = "voice-bench";
        runtimeInputs = [ python ];
        runtimeEnv.VOICE_BENCH_LINES = lines;
        text = ''
          export PYTHONPATH=${path}''${PYTHONPATH:+:$PYTHONPATH}
          exec python3 ${src}/tests/voice/bench/run.py "$@"
        '';
      };
    };
    env.VOICE_BENCH_LINES = lines;
    __darwinAllowLocalNetworking = true;
  }
  ''
    export PYTHONPATH=${path}
    export PYTHONDONTWRITEBYTECODE=1
    python3 -m unittest discover -s ${src}/tests/voice/bench
    touch $out
  ''
