{
  lib,
  stdenv,
  buildPythonPackage,
  callPackage,
  fetchFromGitHub,
  fetchurl,
  espeak-ng,
  protobuf,

  setuptools,
  setuptools-scm,

  aiofiles,
  aiohttp,
  docstring-parser,
  loguru,
  markdown,
  num2words,
  numpy,
  onnxruntime,
  openai,
  pillow,
  pydantic,
  python-dotenv,
  pyyaml,
  soundfile,
  typing-extensions,
  websockets,

  fastapi,
  pytest-aiohttp,
  pytest-asyncio,
  pytest-xdist,
  pytestCheckHook,
  soxr,
}:
let
  sileroLicense = fetchurl {
    url = "https://raw.githubusercontent.com/snakers4/silero-vad/v6.2/LICENSE";
    hash = "sha256-LmPpo4tuj8DHvDfOF0ysoYYocIVsba9Wl8+3heklUgs=";
  };
  transformersLicense = fetchurl {
    url = "https://raw.githubusercontent.com/huggingface/transformers/v5.10.0/LICENSE";
    hash = "sha256-d/1HEN757DwPYiWADgI18VpCWr1KiwNVkSf814JhIEk=";
  };
in
buildPythonPackage (finalAttrs: {
  pname = "pipecat-ai";
  version = "1.19.0";
  pyproject = true;

  src = fetchFromGitHub {
    owner = "pipecat-ai";
    repo = "pipecat";
    tag = "v${finalAttrs.version}";
    hash = "sha256-7wsj+A0WYEb0N3O5d1CXSr1/lC6NlGcv6jD24RWnqvw=";
  };

  build-system = [
    setuptools
    setuptools-scm
  ];

  pythonRelaxDeps = [
    "protobuf"
    "soundfile"
  ];

  dependencies = [
    aiofiles
    aiohttp
    docstring-parser
    loguru
    (callPackage ./loudness.nix { })
    markdown
    num2words
    numpy
    onnxruntime
    openai
    pillow
    (callPackage ./pipecat-resampler.nix { })
    protobuf
    pydantic
    python-dotenv
    pyyaml
    (callPackage ./sentencex.nix { })
    soundfile
    typing-extensions
    websockets
  ];

  postInstall = ''
    licenses=$out/share/licenses/$pname
    install -Dm444 ${sileroLicense} $licenses/silero-vad/LICENSE
    install -Dm444 ${transformersLicense} $licenses/transformers/LICENSE
  '';
  postFixup = "cp -r $out/share/licenses $dist";

  nativeCheckInputs = [
    espeak-ng
    fastapi
    pytest-aiohttp
    pytest-asyncio
    pytest-xdist
    pytestCheckHook
    soxr
  ];

  # The suite's own configuration puts src on the path, ahead of the installed package.
  preCheck = ''
    rm -r src
    cp ${./pipecat_cascade_test.py} tests/test_cascade.py
  '';

  enabledTestPaths = [
    "tests/test_audio_*.py"
    "tests/test_base_input_transport.py"
    "tests/test_base_output_transport.py"
    "tests/test_base_smart_turn_buffer.py"
    "tests/test_cartesia_tts.py"
    "tests/test_cascade.py"
    "tests/test_deepgram_stt.py"
    "tests/test_fastapi_websocket.py"
    "tests/test_frame*.py"
    "tests/test_pipeline*.py"
    "tests/test_protobuf_serializer.py"
    "tests/test_rtvi_client_transport.py"
    "tests/test_sentencex_tokenizer.py"
    "tests/test_sinc_*.py"
    "tests/test_soundfile_mixer.py"
    "tests/test_tts_context_resampling.py"
    "tests/test_user_turn_*.py"
    "tests/test_vad_*.py"
    "tests/test_websocket_*.py"
  ]
  # In the aarch64-linux sandbox onnxruntime aborts at import, for want of /sys/devices/system/cpu,
  # so there no test loads or runs Silero or smart-turn.
  ++ lib.optionals (!stdenv.hostPlatform.isAarch64) [
    "tests/test_default_vad.py"
    "tests/test_local_smart_turn_v3_resample.py"
    "tests/test_silero_vad.py"
  ];

  disabledTests = lib.optionals stdenv.hostPlatform.isAarch64 [
    "test_smart_turn_tells_a_finished_line_from_an_unfinished_one"
  ];

  pythonImportsCheck = [ "pipecat" ];

  meta = {
    description = "Framework for voice and multimodal conversational agents";
    homepage = "https://pipecat.ai";
    changelog = "https://github.com/pipecat-ai/pipecat/blob/v${finalAttrs.version}/CHANGELOG.md";
    license = with lib.licenses; [
      bsd2
      asl20
      mit
    ];
  };
})
