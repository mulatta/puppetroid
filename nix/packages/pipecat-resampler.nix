{
  lib,
  stdenv,
  buildPythonPackage,
  fetchFromGitHub,
  rustPlatform,
  numpy,
  pytestCheckHook,
}:
buildPythonPackage (finalAttrs: {
  pname = "pipecat-resampler";
  version = "0.4.0";
  pyproject = true;

  src = fetchFromGitHub {
    owner = "pipecat-ai";
    repo = "pipecat-resampler";
    tag = "v${finalAttrs.version}";
    hash = "sha256-cZszTqA2bwYowIKpeiMORMERA6/Ogn+QFEYQwVl1pLs=";
  };

  cargoDeps = rustPlatform.fetchCargoVendor {
    inherit (finalAttrs) pname version src;
    hash = "sha256-AwF112qijq0sb2jFHRu8a5bvBjaAs0ghCiW/07kaaFg=";
  };

  nativeBuildInputs = [
    rustPlatform.cargoSetupHook
    rustPlatform.maturinBuildHook
  ];

  postInstall = ''
    bash ${./crate-licenses.sh} crates/python/Cargo.toml ${stdenv.hostPlatform.rust.rustcTarget} \
      "$cargoDeps/source-registry-0" "$out/share/licenses/$pname"
  '';
  postFixup = "cp -r $out/share/licenses $dist";

  nativeCheckInputs = [
    numpy
    pytestCheckHook
  ];

  pythonImportsCheck = [ "pipecat_resampler" ];

  meta = {
    description = "Sinc audio resampler for real-time voice";
    homepage = "https://github.com/pipecat-ai/pipecat-resampler";
    changelog = "https://github.com/pipecat-ai/pipecat-resampler/blob/v${finalAttrs.version}/CHANGELOG.md";
    license = with lib.licenses; [
      bsd2
      mit
    ];
  };
})
