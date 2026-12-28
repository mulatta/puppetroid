{
  lib,
  stdenv,
  buildPythonPackage,
  fetchFromGitHub,
  rustPlatform,
  pytestCheckHook,
}:
buildPythonPackage (finalAttrs: {
  pname = "sentencex";
  version = "1.0.38";
  pyproject = true;

  src = fetchFromGitHub {
    owner = "wikimedia";
    repo = "sentencex";
    tag = "v${finalAttrs.version}";
    hash = "sha256-n8B8tp6CpgzCFpT4HibxzQGTLm9PB8wNbNboQw/iHGc=";
  };

  cargoDeps = rustPlatform.fetchCargoVendor {
    inherit (finalAttrs) pname version src;
    hash = "sha256-qj4UZdgkN1xeqNf43tUxv5CsiX2FHWokDx17yNXMacw=";
  };

  buildAndTestSubdir = "bindings/python";

  nativeBuildInputs = [
    rustPlatform.cargoSetupHook
    rustPlatform.maturinBuildHook
  ];

  postInstall = ''
    install -Dm444 LICENSE -t $out/share/licenses/$pname
    bash ${./crate-licenses.sh} bindings/python/Cargo.toml ${stdenv.hostPlatform.rust.rustcTarget} \
      "$cargoDeps/source-registry-0" "$out/share/licenses/$pname"
    grep -rq "UNICODE, INC. LICENSE AGREEMENT" $out/share/licenses/$pname
  '';
  postFixup = "cp -r $out/share/licenses $dist";

  nativeCheckInputs = [ pytestCheckHook ];
  enabledTestPaths = [ "bindings/python/tests" ];

  pythonImportsCheck = [ "sentencex" ];

  meta = {
    description = "Sentence segmenter for about 300 languages";
    homepage = "https://github.com/wikimedia/sentencex";
    changelog = "https://github.com/wikimedia/sentencex/blob/v${finalAttrs.version}/CHANGELOG.md";
    license = with lib.licenses; [
      mit
      unicode-dfs-2016
    ];
  };
})
