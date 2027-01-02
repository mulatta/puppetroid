{
  config,
  lib,
  utils,
  ...
}:
let
  inherit (lib) mkOption types;
  cfg = config.puppetroid.voice;
  directory = "/run/puppetroid-voice";
  state = "puppetroid-voice";
  sandbox = import ./sandbox.nix;

  address = types.strMatching "https?://[^/]+";
  server =
    model: port: does: verb:
    mkOption {
      type = types.nullOr address;
      default = null;
      example = "http://127.0.0.1:${port}";
      description = ''
        The address of a server that ${does} through the API of OpenAI, such as
        ${model}, without a path. With `null`,
        the vendor `openai` does not ${verb}, and the program refuses an agent
        that asks for it.
      '';
    };
in
{
  options.puppetroid.voice = {
    enable = lib.mkEnableOption ''
      the voice program as the service `puppetroid-voice`. It hears and speaks
      on the calls of a call service for an agent that writes the words. The
      agent speaks [the API of the voice program](voice-api.md) over the socket
      `${directory}/agent.sock`, so the agent runs on this machine. The call
      service and the phone can be on another one, and
      {option}`puppetroid.enable` is not needed here. The directory of the
      socket stays while the service restarts, so a container can bind it
    '';
    package = mkOption {
      type = types.package;
      description = "The package of the voice program. The flake's module sets it.";
    };
    calls = mkOption {
      type = address;
      example = "http://10.0.0.1:7443";
      description = ''
        The address at which this machine reaches the call service, without a
        path. The service listens on
        {option}`puppetroid.adapters.<name>.calls.listen`.
      '';
    };
    tokenFile = mkOption {
      type = types.pathWith {
        inStore = false;
        absolute = true;
      };
      example = "/run/secrets/puppetroid-voice-token";
      description = ''
        A file outside the store that holds the token of the program's client
        in {option}`puppetroid.adapters.<name>.calls.clients`. That client needs
        `dial` for an agent that places calls.
      '';
    };
    group = mkOption {
      type = types.str;
      default = "puppetroid-voice";
      example = "hermes";
      description = ''
        The group whose members may open the socket, and with it place calls
        and hear them. The module declares it. In a container, the group of the
        agent needs the same GID as this one.
      '';
    };
    openai = {
      stt = server "vLLM with Qwen3-ASR" "8000" "writes speech down" "hear";
      tts = server "vLLM-Omni with Qwen3-TTS" "8091" "speaks" "speak";
    };
  };

  config = lib.mkIf cfg.enable {
    users.users.puppetroid-voice = {
      isSystemUser = true;
      inherit (cfg) group;
    };
    users.groups.${cfg.group} = { };

    systemd.tmpfiles.settings.puppetroid-voice.${directory}.d = {
      user = "puppetroid-voice";
      inherit (cfg) group;
      mode = "0750";
    };

    systemd.services.puppetroid-voice = {
      description = "puppetroid voice program";
      wantedBy = [ "multi-user.target" ];
      wants = [ "network-online.target" ];
      after = [ "network-online.target" ];
      serviceConfig = sandbox // {
        ExecStart =
          utils.escapeSystemdExecArgs (
            [
              (lib.getExe' cfg.package "puppetroid-voice")
              "--calls"
              cfg.calls
              "--socket"
              "${directory}/agent.sock"
              "--state-dir"
              "/var/lib/${state}"
            ]
            ++ lib.optionals (cfg.openai.stt != null) [
              "--openai-stt"
              cfg.openai.stt
            ]
            ++ lib.optionals (cfg.openai.tts != null) [
              "--openai-tts"
              cfg.openai.tts
            ]
          )
          + " --token-file %d/token";
        LoadCredential = "token:${cfg.tokenFile}";
        User = "puppetroid-voice";
        Group = cfg.group;
        StateDirectory = state;
        StateDirectoryMode = "0700";
        UMask = "0007";
        ReadWritePaths = directory;
        # onnxruntime reads /proc/cpuinfo.
        ProcSubset = "all";
        # OpenBLAS calls mbind for each buffer, and numpy loads it.
        SystemCallFilter = sandbox.SystemCallFilter ++ [ "mbind" ];
        Restart = "on-failure";
        RestartSec = 5;
      };
    };
  };
}
