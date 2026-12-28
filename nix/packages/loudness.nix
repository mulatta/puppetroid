{
  lib,
  buildPythonPackage,
  fetchPypi,
  cmake,
  ninja,
  numpy,
  pybind11,
  scikit-build-core,
  pytestCheckHook,
  soundfile,
}:
buildPythonPackage (finalAttrs: {
  pname = "loudness";
  version = "0.2.0";
  pyproject = true;

  # The repository names a submodule by an SSH URL, which a fetch in the sandbox cannot use.
  src = fetchPypi {
    inherit (finalAttrs) pname version;
    hash = "sha256-KC2lCPwyUfzMEylz1+PcMuG3OI9jKKPuFocIzkfLdXY=";
  };

  nativeBuildInputs = [
    cmake
    ninja
  ];
  dontUseCmakeConfigure = true;

  build-system = [
    numpy
    pybind11
    scikit-build-core
  ];
  dependencies = [ numpy ];

  postInstall = ''
    licenses=$out/share/licenses/$pname
    install -Dm444 doc/license/libebur128.txt -t $licenses
    install -Dm444 vendor/gcem/{LICENSE,NOTICE.txt} -t $licenses/gcem
    install -Dm444 vendor/thread-pool/LICENSE.txt -t $licenses/thread-pool
    install -Dm444 ${pybind11.src}/LICENSE -t $licenses/pybind11
  '';
  postFixup = "cp -r $out/share/licenses $dist";

  nativeCheckInputs = [
    pytestCheckHook
    soundfile
  ];

  pythonImportsCheck = [ "loudness" ];

  meta = {
    description = "Integrated loudness in LUFS, by ITU-R BS.1770 and EBU R 128";
    homepage = "https://github.com/iver56/loudness";
    changelog = "https://github.com/iver56/loudness/blob/${finalAttrs.version}/CHANGELOG.md";
    license = with lib.licenses; [
      mit
      asl20
      bsd3
    ];
  };
})
