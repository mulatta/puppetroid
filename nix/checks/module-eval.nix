{
  lib,
  path,
  nixosSystem,
  runCommand,
  module,
  kakaotalkModule,
}:
let
  whole = import (path + "/nixos/modules/module-list.nix");

  parts =
    map (name: path + "/nixos/modules/${name}.nix") [
      "config/system-path"
      "config/users-groups"
      "misc/extra-arguments"
      "misc/ids"
      "misc/nixpkgs"
      "misc/version"
      "programs/shadow"
      "security/polkit"
      "services/hardware/bluetooth"
      "services/networking/firewall"
      "services/networking/nftables"
      "services/networking/ssh/sshd"
      "services/system/dbus"
      "system/boot/kernel"
      "system/boot/stage-1"
      "system/boot/systemd"
      "system/boot/systemd/journald"
      "system/etc/etc"
      "virtualisation/nixos-containers"
    ]
    ++ [ { _module.check = false; } ];

  machine = machineOn "x86_64-linux" parts [ ];

  machineOn =
    system: baseModules: modules:
    let
      pkgs = import path { inherit system; };
    in
    settings:
    (nixosSystem {
      system = null;
      inherit baseModules;
      modules = modules ++ [
        module
        {
          nixpkgs = { inherit pkgs; };
          boot.loader.grub.enable = false;
          fileSystems."/" = {
            device = "none";
            fsType = "tmpfs";
          };
          system.stateVersion = "26.05";
          puppetroid = lib.mkMerge [
            {
              enable = true;
              devices.phone1.apps = {
                "com.example.listed" = { };
                "com.example.contacts".permissions."android.permission.READ_CONTACTS" = "grant";
                "com.example.messenger" = {
                  state = "installed";
                  permissions."android.permission.POST_NOTIFICATIONS" = "grant";
                  appops.package.RUN_IN_BACKGROUND = "allow";
                  notifications = true;
                };
              };
            }
            settings
          ];
        }
      ];
    }).config;

  json = config: config.environment.etc."puppetroid/config.json".source.value;

  fails =
    config:
    !(builtins.tryEval (
      builtins.deepSeq {
        inherit (json config) devices adapters;
      } true
    )).success;

  failed = config: map (a: a.message) (lib.filter (a: !a.assertion) config.assertions);

  expect =
    what: actual: expected:
    lib.assertMsg (
      actual == expected
    ) "${what}: ${builtins.toJSON actual} is not ${builtins.toJSON expected}";

  plain = machine { };

  client =
    settings:
    machine {
      clients.agent = lib.mkMerge [
        {
          device = "phone1";
          tokenHash = hash "0";
        }
        settings
      ];
    };

  clients = machine {
    clients = {
      agent = {
        device = "phone1";
        tokenHash = hash "0";
        apps = [
          "com.example.shop"
          "com.example.map"
          "com.example.shop"
        ];
        capture = [ "com.example.map" ];
        readOnly = true;
      };
      alice = {
        device = "phone1";
        tokenHash = hash "1";
        apps = "all";
        capture = "all";
        take = true;
        shell = true;
        configure = true;
        audit = true;
        services = true;
      };
    };
  };

  invented = runCommand "puppetroid-invented" { } "mkdir $out";

  hash = digit: "sha256:${lib.strings.replicate 64 digit}";

  chat =
    settings:
    machine {
      adapters.invented = {
        device = "phone1";
        package = invented;
        chat = lib.mkMerge [
          {
            enable = true;
            clients.first = {
              tokenHash = hash "0";
              send = "listed";
            };
          }
          settings
        ];
      };
    };

  sharing =
    settings:
    machine {
      adapters.invented = lib.mkMerge [
        {
          device = "phone1";
          package = invented;
          chat = {
            enable = true;
            clients.first = {
              tokenHash = hash "0";
              send = "listed";
            };
          };
        }
        settings
      ];
    };

  served = chat {
    listen = "10.0.0.1:7441";
    clients.second = {
      tokenHash = hash "1";
      send = "none";
    };
  };

  unit = served.systemd.services.puppetroid-invented;

  paced =
    sendsPerMinute:
    (chat {
      listen = "10.0.0.1:7441";
      inherit sendsPerMinute;
    }).systemd.services.puppetroid-invented.serviceConfig.ExecStart;

  opened =
    settings:
    machine {
      gateway = lib.mkMerge [
        { enable = true; }
        settings
      ];
    };

  agents = screenMcp: {
    device = "phone1";
    screenMcp = {
      enable = true;
      apps = "all";
    }
    // screenMcp;
  };
  long = lib.strings.replicate 32 "a";

  moved =
    settings:
    let
      message = lib.concatStrings (failed (machine settings));
      lines = lib.filter (lib.hasPrefix "  ") (lib.splitString "\n" message);
      pasted = import (builtins.toFile "pasted.nix" "{ ${lib.concatStrings lines} }");
      after = machine (
        lib.mkMerge [
          (removeAttrs settings [ "adapters" ])
          pasted.puppetroid
        ]
      );
      leftOut =
        why:
        let
          found =
            builtins.match ".*No lines are here for ([^.]*), because another client has the same ${why}.*"
              (lib.replaceStrings [ "\n" ] [ " " ] message);
        in
        if found == null then null else lib.head found;
    in
    {
      failed = failed after;
      clients = lib.attrNames after.puppetroid.clients;
      unnamed = leftOut "name";
      shared = leftOut "token";
    };

  calls =
    settings:
    machine {
      operators = [ "alice" ];
      adapters.calls = {
        device = "phone1";
        package = invented;
        claims = [ "calls" ];
        calls = lib.mkMerge [
          {
            enable = true;
            clients.first.tokenHash = hash "0";
          }
          settings
        ];
      };
    };

  answering = calls {
    listen = "10.0.0.1:7443";
    longestCall = 60;
    longestTaken = 1200;
    country = "+82";
    nationalPrefix = "0";
    others = "decline";
    dialsPerDay = 5;
    keepRecordings = 7;
    neverDial = [
      "+8260"
      "+82505"
    ];
    clients.first.record = "off";
    clients.second = {
      tokenHash = hash "1";
      take = true;
      dial = "listed";
      record = "both";
    };
  };

  answerer = answering.systemd.services.puppetroid-calls;

  voice =
    settings:
    machineOn "x86_64-linux" whole [ ] {
      enable = lib.mkForce false;
      voice = lib.mkMerge [
        {
          enable = true;
          package = invented;
          calls = "http://phone.example:7443";
          tokenFile = "/run/secrets/voice-token";
        }
        settings
      ];
    };

  talking = voice {
    group = "agents";
    openai.stt = "http://10.0.0.1:8000";
    openai.tts = "http://10.0.0.1:8091";
  };

  talker = talking.systemd.services.puppetroid-voice.serviceConfig;

  renamed = machine {
    adapters.invented = {
      device = "phone1";
      package = invented;
      conversation = {
        enable = true;
        listen = "10.0.0.1:7441";
        clients.first = {
          tokenHash = hash "0";
          send = "listed";
        };
        clients.second = {
          tokenHash = hash "1";
          send = "none";
        };
      };
    };
  };

  renameWarnings =
    config: lib.filter (lib.hasPrefix "puppetroid.adapters.invented: ") config.warnings;

  required = machine {
    adapters.messenger = {
      device = "phone1";
      user = "puppetroid-messenger";
      requires.apps."com.example.contacts" = {
        state = "installed";
        notifications = true;
      };
    };
  };

  operated = machine {
    operators = [ "alice" ];
    adapters.invented = {
      device = "phone1";
      package = invented;
      chat = {
        enable = true;
        clients.first = {
          tokenHash = hash "0";
          send = "listed";
        };
      };
    };
  };

  relay = operated.systemd.services."puppetroid-invented-cli@".serviceConfig;

  textingWith =
    settings:
    machine (
      lib.mkMerge [
        {
          adapters.sms = {
            device = "phone1";
            package = invented;
            claims = [ "sms" ];
            chat = {
              enable = true;
              clients.first = {
                tokenHash = hash "0";
                send = "listed";
              };
            };
          };
        }
        settings
      ]
    );

  texting = country: textingWith { adapters.sms.sms = { inherit country; }; };

  texts = machine {
    adapters.texts = {
      device = "phone1";
      user = "puppetroid-texts";
      requires.sms = true;
    };
  };

  agent = machine {
    adapters.agent = {
      device = "phone1";
      user = "puppetroid-agent";
      requires.calls = true;
    };
  };

  sounding =
    settings:
    machine (
      lib.mkMerge [
        {
          devices.phone1 = {
            calls = true;
            audioLink.enable = true;
          };
        }
        settings
      ]
    );

  drivers = machine {
    adapters.agent = {
      device = "phone1";
      requires.screen = true;
    };
    adapters.helper = {
      device = "phone1";
      requires.screen = true;
    };
  };

  messenger = "notifications/com.example.messenger";

  keeping =
    settings:
    machine {
      devices.phone1 = lib.mkMerge [
        {
          unlistedApps = "remove";
          keepApps = [
            "com.example.maps"
            "com.example.shop.*"
          ];
        }
        settings
      ];
    };

  passes = config: !(fails config) && failed config == [ ];

  kakaotalkWith =
    chat:
    machineOn "aarch64-linux" whole [ kakaotalkModule ] {
      adapters.kakaotalk = {
        device = "phone1";
        chat = {
          enable = true;
          clients.first = {
            tokenHash = hash "0";
            send = "listed";
          };
        }
        // chat;
      };
    };

  kakaotalk = kakaotalkWith { };

  claimed = machine {
    devices.phone2 = { };
    adapters.texts = {
      device = "phone1";
      claims = [ "sms" ];
    };
    adapters.watcher = {
      device = "phone2";
      claims = [ messenger ];
    };
    adapters.agent = {
      device = "phone2";
      claims = [
        "sms"
        "notifications/com.example.contacts"
        "calls"
        "sms"
      ];
    };
    adapters.reader.device = "phone2";
  };

  stated =
    toml: settings:
    machine {
      adapters.agent = lib.mkMerge [
        {
          device = "phone1";
          rights = builtins.toFile "puppetroid.toml" toml;
        }
        settings
      ];
    };

  macros = ''
    app = "com.example.messenger"
    claims = ["notifications"]

    [macro.fetch]
    tap = ["progress"]

    [macro.send]
    tap = ["submit_button"]
    text = ["message"]
  '';
in
assert expect "the apps of a device"
  (lib.getAttrs [
    "apps"
    "permissions"
    "appops"
    "notifications"
  ] (json plain).devices.phone1)
  {
    apps = {
      "com.example.listed" = { };
      "com.example.contacts" = { };
      "com.example.messenger".state = "installed";
    };
    permissions = {
      "com.example.contacts"."android.permission.READ_CONTACTS" = "grant";
      "com.example.messenger"."android.permission.POST_NOTIFICATIONS" = "grant";
    };
    appops."com.example.messenger" = {
      uid = { };
      package.RUN_IN_BACKGROUND = "allow";
    };
    notifications = [ "com.example.messenger" ];
  };
assert expect "an app that an adapter requires"
  (json required).devices.phone1.apps."com.example.contacts"
  { state = "installed"; };
assert expect "the notifications of a device with an adapter"
  (json required).devices.phone1.notifications
  [
    "com.example.contacts"
    "com.example.messenger"
  ];
assert expect "an adapter's requires"
  (lib.getAttrs [
    "apps"
    "notifications"
  ] (json required).adapters.messenger.requires)
  {
    apps."com.example.contacts".state = "installed";
    notifications = [ "com.example.contacts" ];
  };
assert expect "sms, off by default so that the owner revokes it"
  {
    device = (json plain).devices.phone1.sms;
    required = (json texts).devices.phone1.sms;
    adapter = (json texts).adapters.texts.requires.sms;
  }
  {
    device = false;
    required = true;
    adapter = true;
  };
assert lib.assertMsg (fails (machine {
  devices.phone1.sms = false;
  adapters.texts = {
    device = "phone1";
    user = "puppetroid-texts";
    requires.sms = true;
  };
})) "two values for the sms of one device pass evaluation";
assert expect "calls, off by default so that the owner takes the dialer role away"
  {
    device = (json plain).devices.phone1.calls;
    required = (json agent).devices.phone1.calls;
    adapter = (json agent).adapters.agent.requires.calls;
  }
  {
    device = false;
    required = true;
    adapter = true;
  };
assert lib.assertMsg (fails (machine {
  devices.phone1.calls = false;
  adapters.agent = {
    device = "phone1";
    user = "puppetroid-agent";
    requires.calls = true;
  };
})) "two values for the calls of one device pass evaluation";
assert expect "the audio link, off by default, whose socket opens to its helper only"
  (map
    (config: {
      link = (json config).devices.phone1.audioLink or null;
      name = (json config).devices.phone1.radioName or null;
      acl = map (
        command: lib.last (lib.splitString "/bin/" command)
      ) config.systemd.services.puppetroid.serviceConfig.ExecStartPost or [ ];
      failed = failed config;
    })
    [
      agent
      (sounding { })
      (sounding {
        operators = [ "alice" ];
        devices.phone1.audioLink.name = "Desk";
      })
    ]
  )
  [
    {
      link = null;
      name = null;
      acl = [ ];
      failed = [ ];
    }
    {
      link = "puppetroid-audio";
      name = "puppetroid";
      acl = [ "setfacl -m u:puppetroid-audio:rw /run/puppetroid/audio.sock" ];
      failed = [ ];
    }
    {
      link = "puppetroid-audio";
      name = "Desk";
      acl = [
        "setfacl -m g:puppetroid-operators:rw /run/puppetroid/owner.sock"
        "setfacl -m u:puppetroid-audio:rw /run/puppetroid/audio.sock"
      ];
      failed = [ ];
    }
  ];
assert expect "dial, off by default, with its limits when it is on"
  (map (config: (json config).devices.phone1.dial or null) [
    (sounding { })
    (sounding { devices.phone1.dial.enable = true; })
    (sounding {
      devices.phone1.dial = {
        enable = true;
        ring = 30;
        longest = 600;
      };
    })
  ])
  [
    null
    {
      ring = 60;
      longest = 3600;
    }
    {
      ring = 30;
      longest = 600;
    }
  ];
assert expect "dial without an audio link"
  (failed (machine {
    devices.phone1 = {
      calls = true;
      dial.enable = true;
    };
  }))
  [
    "puppetroid.devices.phone1.dial: a call that the owner dials needs its audio, so it needs audioLink.enable = true."
  ];
assert lib.assertMsg (fails (machine {
  adapters.agent = {
    device = "phone1";
    requires.dial.enable = true;
  };
})) "an adapter that requires dial passes evaluation";
assert expect "an audio link without calls"
  (failed (machine {
    devices.phone1.audioLink.enable = true;
  }))
  [
    "puppetroid.devices.phone1.audioLink: the audio link carries the audio of calls, so it needs calls = true."
  ];
assert expect "a helper that is someone else"
  (map (settings: lib.length (failed (sounding settings))) [
    { operators = [ "puppetroid-audio" ]; }
    {
      adapters.agent = {
        device = "phone1";
        user = "puppetroid-audio";
      };
    }
    {
      devices.phone2 = {
        calls = true;
        audioLink.enable = true;
      };
    }
    { adapters.audio.device = "phone1"; }
  ])
  [
    1
    1
    1
    1
  ];
assert expect "the parts of the audio link, which run only with it"
  (map
    (config: {
      units = lib.intersectLists [
        "bluetooth"
        "puppetroid-audio"
        "puppetroid-bluealsa"
      ] (lib.attrNames config.systemd.services);
      inherit (config.hardware.bluetooth) powerOnBoot;
      codecs = lib.filter (lib.hasPrefix "--codec") (
        lib.splitString " " (config.systemd.services.puppetroid-bluealsa.serviceConfig.ExecStart or "")
      );
    })
    [
      agent
      (sounding { })
      (sounding { devices.phone1.audioLink.wideband = false; })
    ]
  )
  [
    {
      units = [ ];
      powerOnBoot = true;
      codecs = [ ];
    }
    {
      units = [
        "bluetooth"
        "puppetroid-audio"
        "puppetroid-bluealsa"
      ];
      powerOnBoot = false;
      codecs = [ ];
    }
    {
      units = [
        "bluetooth"
        "puppetroid-audio"
        "puppetroid-bluealsa"
      ];
      powerOnBoot = false;
      codecs = [ "--codec=-mSBC" ];
    }
  ];
assert lib.assertMsg (fails (machine {
  adapters.agent = {
    device = "phone1";
    requires.audioLink.enable = true;
  };
})) "an adapter that requires an audio link passes evaluation";
assert expect "screen, off by default, and shared by two adapters of one device"
  {
    device = (json plain).devices.phone1.screen;
    plain = (json texts).adapters.texts.requires.screen;
    required = (json drivers).devices.phone1.screen;
    agent = (json drivers).adapters.agent.requires.screen;
    helper = (json drivers).adapters.helper.requires.screen;
  }
  {
    device = false;
    plain = false;
    required = true;
    agent = true;
    helper = true;
  };
assert lib.assertMsg (passes drivers) "two adapters that require the screen of one device fail";
assert lib.assertMsg (fails (machine {
  devices.phone1.apps."com.example.messenger".state = "disabled";
})) "two states for one app pass evaluation";
assert lib.assertMsg (fails (machine {
  devices.phone1.apps."com.example.listed".notifications = false;
  adapters.messenger = {
    device = "phone1";
    user = "puppetroid-messenger";
    requires.apps."com.example.listed".notifications = true;
  };
})) "two values for the notifications of one app pass evaluation";
assert expect "the apps that a device keeps"
  {
    plain = (json plain).devices.phone1.keepApps;
    keeping = (json (keeping { })).devices.phone1.keepApps;
  }
  {
    plain = [ ];
    keeping = [
      "com.example.maps"
      "com.example.shop.*"
    ];
  };
assert expect "patterns that keep apps that unlistedApps keeps anyway"
  (failed (keeping {
    unlistedApps = lib.mkForce "keep";
  }))
  [
    "puppetroid.devices.phone1.keepApps: unlistedApps is \"keep\", so no unlisted app is removed and the patterns would do nothing. Set unlistedApps = \"remove\" or remove keepApps."
  ];
assert expect "patterns other than a package name or a prefix of one"
  (map
    (
      pattern:
      (builtins.tryEval (
        builtins.deepSeq (keeping { keepApps = [ pattern ]; }).puppetroid.devices.phone1.keepApps true
      )).success
    )
    [
      "*"
      ".*"
      "com.example.shop*"
      "com.*.shop"
      "com.example."
      "com.example.**"
    ]
  )
  [
    false
    false
    false
    false
    false
    false
  ];
assert lib.assertMsg (fails (machine {
  devices.phone1.unlistedApps = "remove";
  adapters.messenger = {
    device = "phone1";
    requires.keepApps = [ "com.example.maps" ];
  };
})) "an adapter's requires sets keepApps";
assert expect "the seconds that the server stays after an op"
  {
    plain = (json plain).devices.phone1.serverIdle;
    warm =
      (json (machine {
        devices.phone1.serverIdle = 10;
      })).devices.phone1.serverIdle;
  }
  {
    plain = 0;
    warm = 10;
  };
assert lib.assertMsg (fails (machine {
  adapters.agent = {
    device = "phone1";
    requires.serverIdle = 10;
  };
})) "an adapter's requires sets serverIdle";
assert expect "how long an agent holds the screen"
  {
    plain = { inherit ((json plain).devices.phone1) holdIdle holdTimeout; };
    short = {
      inherit
        ((json (machine {
          devices.phone1.holdIdle = 0;
          devices.phone1.holdTimeout = 60;
        })).devices.phone1
        )
        holdIdle
        holdTimeout
        ;
    };
  }
  {
    plain = {
      holdIdle = 30;
      holdTimeout = 300;
    };
    short = {
      holdIdle = 0;
      holdTimeout = 60;
    };
  };
assert lib.assertMsg (fails (machine {
  adapters.agent = {
    device = "phone1";
    requires.holdIdle = 10;
  };
})) "an adapter's requires sets holdIdle";
assert lib.assertMsg (fails (machine {
  adapters.agent = {
    device = "phone1";
    requires.holdTimeout = 10;
  };
})) "an adapter's requires sets holdTimeout";
assert expect "the bytes that an adapter puts on the phone"
  {
    plain = (json plain).devices.phone1.share;
    more =
      (json (machine {
        devices.phone1.share.maxBytes = 10;
      })).devices.phone1.share;
  }
  {
    plain.maxBytes = 104857600;
    more.maxBytes = 10;
  };
assert lib.assertMsg (fails (machine {
  adapters.agent = {
    device = "phone1";
    requires.share.maxBytes = 10;
  };
})) "an adapter's requires sets share";
assert expect "the popups that a device knows"
  {
    plain = (json plain).devices.phone1.popups;
    known =
      (json (machine {
        devices.phone1.apps."com.example.shop".popups.notice = {
          when.text = "Do not show again";
          tap = {
            res_id = "com.example.shop:id/close";
            index = 0;
          };
        };
      })).devices.phone1.popups;
  }
  {
    plain = { };
    known."com.example.shop".notice = {
      when.text = "Do not show again";
      tap = {
        res_id = "com.example.shop:id/close";
        index = 0;
      };
    };
  };
assert lib.assertMsg (fails (machine {
  adapters.messenger = {
    device = "phone1";
    user = "puppetroid-messenger";
    requires.apps."com.example.shop".popups.notice = {
      when.text = "Do not show again";
      tap.text = "Close";
    };
  };
})) "an adapter's requires sets popups";
assert expect "an APK without a state" (failed (machine {
  devices.phone1.apps."com.example.listed".apk = ./module-eval.nix;
})) [ "puppetroid.devices.phone1.apps.com.example.listed.apk: an APK needs a state." ];
assert expect "a chat adapter's user"
  {
    inherit (served.users.users.puppetroid-invented) isSystemUser group;
    adapters = lib.elem "puppetroid-invented" served.users.groups.puppetroid-adapters.members;
    registered = (json served).adapters.invented.user;
  }
  {
    isSystemUser = true;
    group = "puppetroid-invented";
    adapters = true;
    registered = "puppetroid-invented";
  };
assert expect "a chat adapter's unit"
  {
    inherit (unit) requires;
    after = lib.elem "puppetroid.service" unit.after;
    inherit (unit.serviceConfig)
      ExecStart
      User
      Group
      StateDirectory
      ;
  }
  {
    requires = [ "puppetroid.service" ];
    after = true;
    ExecStart = lib.concatMapStringsSep " " (arg: ''"${arg}"'') [
      "${invented}/bin/puppetroid-invented"
      "serve"
      "--listen"
      "10.0.0.1:7441"
      "--client"
      "first=${hash "0"}"
      "--read"
      "first=listed"
      "--send"
      "first=listed"
      "--client"
      "second=${hash "1"}"
      "--read"
      "second=listed"
      "--send"
      "second=none"
      "--reply-lifetime"
      "600"
      "--max-file-bytes"
      "20971520"
      "--max-total-bytes"
      "104857600"
      "--max-sent-file-bytes"
      "104857600"
    ];
    User = "puppetroid-invented";
    Group = "puppetroid-invented";
    StateDirectory = "puppetroid-invented";
  };
assert expect "the sends per minute that a host sets"
  (chat {
    listen = "10.0.0.1:7441";
    clients.second = {
      tokenHash = hash "1";
      send = "none";
    };
    sendsPerMinute = 45;
  }).systemd.services.puppetroid-invented.serviceConfig.ExecStart
  ''${unit.serviceConfig.ExecStart} "--sends-per-minute" "45"'';
assert expect "the largest file that a client of a chat adapter sends" (lib.hasInfix
  ''"--max-sent-file-bytes" "10"''
  (machine {
    devices.phone1.share.maxBytes = 10;
    adapters.invented = {
      device = "phone1";
      package = invented;
      chat = {
        enable = true;
        clients.first = {
          tokenHash = hash "0";
          send = "listed";
        };
      };
    };
  }).systemd.services.puppetroid-invented.serviceConfig.ExecStart
) true;
assert lib.all
  (
    sendsPerMinute:
    expect "the sends per minute at the edge ${toString sendsPerMinute}"
      (lib.takeEnd 2 (lib.splitString " " (paced sendsPerMinute)))
      [
        "\"--sends-per-minute\""
        "\"${toString sendsPerMinute}\""
      ]
  )
  [
    1
    60000
  ];
assert expect "a client of a chat adapter that reads any chat" (lib.hasInfix
  ''"--read" "first=any"''
  (chat {
    clients.first.read = "any";
  }).systemd.services.puppetroid-invented.serviceConfig.ExecStart
) true;
assert expect "where the client of a chat adapter sends"
  (map
    (
      settings:
      lib.match ".*(\"--send\" \"first=[^\"]*\").*" (chat settings)
      .systemd.services.puppetroid-invented.serviceConfig.ExecStart
    )
    [
      { }
      { clients.first.send = lib.mkForce "any"; }
    ]
  )
  [
    [ ''"--send" "first=listed"'' ]
    [ ''"--send" "first=any"'' ]
  ];
assert lib.all
  (
    sendsPerMinute:
    lib.assertMsg (
      !(builtins.tryEval (paced sendsPerMinute)).success
    ) "${toString sendsPerMinute} sends in a minute pass evaluation"
  )
  [
    0
    60001
    1000000000000000000
  ];
assert expect "the uiautomator server of a machine without adapters, for puppetroid run"
  (plain.systemd.services.puppetroid.environment.PUPPETROID_UIAUTOMATOR_APK or null)
  "${plain.puppetroid.uiautomator.apk}";
assert expect "the command on the PATH" (lib.any (
  p: p.name == "puppetroid-invented"
) served.environment.systemPackages) true;
assert expect "an adapter without chat"
  {
    units = lib.attrNames (
      lib.filterAttrs (n: _: lib.hasPrefix "puppetroid-" n) required.systemd.services
    );
    user = required.users.users ? puppetroid-messenger;
  }
  {
    units = [ ];
    user = false;
  };
assert expect "the country of an SMS adapter's numbers, unset unless the host sets it"
  (map
    (
      country:
      (texting country).systemd.services.puppetroid-sms.environment.PUPPETROID_SMS_NATIONAL or null
    )
    [
      null
      "+82"
    ]
  )
  [
    null
    "+82"
  ];
assert lib.assertMsg (
  !(builtins.tryEval (texting "82")
    .systemd.services.puppetroid-sms.environment.PUPPETROID_SMS_NATIONAL).success
) "a country without a + passes evaluation";
assert expect "the country of an SMS adapter that runs no service"
  (map
    (
      settings:
      let
        config = textingWith (
          lib.mkMerge [
            { adapters.sms.sms.country = "+82"; }
            settings
          ]
        );
      in
      {
        service = config.systemd.services ? puppetroid-sms;
        warnings = lib.filter (lib.hasPrefix "puppetroid.adapters.sms: ") config.warnings;
      }
    )
    [
      { }
      { adapters.sms.chat.enable = lib.mkForce false; }
      { enable = lib.mkForce false; }
    ]
  )
  [
    {
      service = true;
      warnings = [ ];
    }
    {
      service = false;
      warnings = [
        "puppetroid.adapters.sms: sms.country has no effect without chat.enable."
      ];
    }
    {
      service = false;
      warnings = [ ];
    }
  ];
assert expect "a chat adapter's client that does not say whether it may send"
  (builtins.tryEval
    (chat { clients.second.tokenHash = hash "1"; })
    .systemd.services.puppetroid-invented.serviceConfig.ExecStart
  ).success
  false;
assert expect "a chat adapter with an empty, a bad, or a shared client"
  (map failed [
    (chat { clients = lib.mkForce { }; })
    (chat { clients.Second.tokenHash = hash "1"; })
    (chat { clients.second.tokenHash = hash "0"; })
    (chat {
      maxFileBytes = 2;
      maxTotalBytes = 1;
    })
  ])
  [
    [ "puppetroid.adapters.invented.chat.clients is empty, so the adapter would not start." ]
    [
      "A name in puppetroid.adapters.invented.chat.clients does not start with a lower-case letter and go on with up to 31 lower-case letters, digits and hyphens."
    ]
    [
      "Two clients in puppetroid.adapters.invented.chat.clients have the same tokenHash, so a token would not name one client."
    ]
    [
      "puppetroid.adapters.invented.chat.maxFileBytes is above maxTotalBytes, so the adapter would not start."
    ]
  ];
assert expect "what the owner reads of the clients, and the gateway"
  {
    inherit (json clients) clients gateway;
    inherit ((json clients).devices.phone1) screen;
    shop = (json clients).devices.phone1.apps."com.example.shop";
    user = clients.users.users.puppetroid-gateway.isSystemUser;
    group = lib.elem "puppetroid-gateway" clients.systemd.services.puppetroid.serviceConfig.SupplementaryGroups;
    none = (json plain).clients;
  }
  {
    clients = {
      agent = {
        tokenHash = hash "0";
        device = "phone1";
        apps = [
          "com.example.map"
          "com.example.shop"
        ];
        capture = [ "com.example.map" ];
        readOnly = true;
        take = false;
        shell = false;
        configure = false;
        audit = false;
        services = false;
      };
      alice = {
        tokenHash = hash "1";
        device = "phone1";
        apps = "all";
        capture = "all";
        readOnly = false;
        take = true;
        shell = true;
        configure = true;
        audit = true;
        services = true;
      };
    };
    gateway = "puppetroid-gateway";
    screen = true;
    shop = {
      state = "installed";
    };
    user = true;
    group = true;
    none = { };
  };
assert expect "the phone of a client, as an adapter with screenMcp declared it"
  (
    let
      phone =
        apps:
        (json (machine {
          devices.phone1.unlistedApps = "remove";
          clients.agent = {
            device = "phone1";
            tokenHash = hash "0";
            inherit apps;
          };
        })).devices.phone1;
      declared = apps: { inherit (phone apps) apps screen unlistedApps; };
    in
    map declared [
      [
        "com.example.shop"
        "com.example.messenger"
      ]
      "all"
    ]
  )
  (
    let
      apps = {
        "com.example.contacts" = { };
        "com.example.listed" = { };
        "com.example.messenger".state = "installed";
      };
    in
    [
      {
        apps = apps // {
          "com.example.shop".state = "installed";
        };
        screen = false;
        unlistedApps = "remove";
      }
      {
        inherit apps;
        screen = true;
        unlistedApps = "remove";
      }
    ]
  );
assert expect "a client that the host gives no choice, nothing, too much, or another's token"
  (map failed [
    (client { })
    (client { apps = [ ]; })
    (client {
      apps = [ "com.example.shop" ];
      capture = [ "com.example.map" ];
    })
    (client {
      apps = "all";
      device = lib.mkForce "phone2";
    })
    (machine {
      clients = lib.genAttrs [ "first" "second" ] (_: {
        device = "phone1";
        tokenHash = hash "0";
        apps = "all";
      });
    })
    (machine {
      clients.First = {
        device = "phone1";
        tokenHash = hash "0";
        apps = "all";
      };
    })
  ])
  [
    [
      "puppetroid.clients.agent.apps is not set. List the packages that the client may use, such as [ \"com.example.shop\" ], or write \"all\" to give it every app of the phone, the settings and each messenger included."
    ]
    [
      "puppetroid.clients.agent: apps is empty and no other right is set, so the client could do nothing."
    ]
    [
      "puppetroid.clients.agent.capture: com.example.map is not in apps, so the client may not use it. Add it there, or remove it here."
    ]
    [ "puppetroid.clients.agent.device: no device phone2 is declared on this machine." ]
    [
      "Two clients in puppetroid.clients have the same tokenHash, so a token would not name one client."
    ]
    [
      "A name in puppetroid.clients does not start with a lower-case letter and go on with up to 31 lower-case letters, digits and hyphens."
    ]
  ];
assert expect "a client that only has a right beside the screen" (failed (client {
  apps = [ ];
  audit = true;
})) [ ];
assert expect "the user of the gateway as an operator and as an adapter's"
  (map failed [
    (machine { operators = [ "puppetroid-gateway" ]; })
    (machine {
      adapters.other = {
        device = "phone1";
        user = "puppetroid-gateway";
      };
    })
  ])
  [
    [
      "puppetroid.operators: puppetroid-gateway is the user of the gateway, and the gateway is no operator."
    ]
    [
      "puppetroid.adapters.other.user: an adapter runs as a user of its own, not as puppetroid-gateway."
    ]
  ];
assert expect "the unit of the gateway, which goes on while the owner stops"
  (
    let
      unit = (opened { listen = "10.0.0.1:7442"; }).systemd.services.puppetroid-gateway;
    in
    {
      requires = unit.requires or [ ];
      inherit (unit) wants;
      after = lib.elem "puppetroid.service" unit.after;
      inherit (unit.serviceConfig)
        ExecStart
        User
        Group
        NoNewPrivileges
        ProtectSystem
        ;
    }
  )
  {
    requires = [ ];
    wants = [ "puppetroid.service" ];
    after = true;
    ExecStart = lib.concatMapStringsSep " " (arg: ''"${arg}"'') [
      (lib.getExe plain.puppetroid.package)
      "gateway"
      "--listen"
      "10.0.0.1:7442"
    ];
    User = "puppetroid-gateway";
    Group = "puppetroid-gateway";
    NoNewPrivileges = true;
    ProtectSystem = "strict";
  };
assert expect "no gateway by default, and its address where the MCP adapter had it"
  [
    (plain.systemd.services ? puppetroid-gateway)
    (opened { }).puppetroid.gateway.listen
  ]
  [
    false
    "127.0.0.1:7442"
  ];
assert expect "what a config with screenMcp has to become"
  (failed (machine {
    adapters.agent = agents {
      apps = [
        "com.example.shop"
        "com.example.map"
      ];
      capture = [ "com.example.map" ];
      clients.first.tokenHash = hash "0";
      clients.second.tokenHash = hash "1";
    };
    adapters.limited = agents {
      listen = "10.0.0.1:7443";
      clients.first.tokenHash = hash "2";
    };
  }))
  [
    ''
      puppetroid.adapters.<name>.screenMcp is gone. An agent is a client with a token now, and the gateway serves MCP to it. Remove the adapters agent, limited, move what they set in requires to puppetroid.devices.<name>, and write this:

        puppetroid.gateway.enable = true;
        puppetroid.gateway.listen = "127.0.0.1:7442";
        puppetroid.clients.agent-first.apps = [ "com.example.shop" "com.example.map" ];
        puppetroid.clients.agent-first.capture = [ "com.example.map" ];
        puppetroid.clients.agent-first.device = "phone1";
        puppetroid.clients.agent-first.tokenHash = "${hash "0"}";
        puppetroid.clients.second.apps = [ "com.example.shop" "com.example.map" ];
        puppetroid.clients.second.capture = [ "com.example.map" ];
        puppetroid.clients.second.device = "phone1";
        puppetroid.clients.second.tokenHash = "${hash "1"}";
        puppetroid.clients.limited-first.apps = "all";
        puppetroid.clients.limited-first.device = "phone1";
        puppetroid.clients.limited-first.tokenHash = "${hash "2"}";

      The tokens of these clients stay as they are. The gateway has one address, so the clients of 10.0.0.1:7443 have to change theirs.''
  ];
assert expect
  "the clients that the lines for screenMcp declare, and those that the host has to settle"
  (map moved [
    {
      adapters.agent = agents {
        clients.${long}.tokenHash = hash "0";
        clients."let".tokenHash = hash "1";
      };
      adapters.limited = agents { clients.${long}.tokenHash = hash "2"; };
    }
    {
      adapters.agent = agents { clients.first.tokenHash = hash "0"; };
      adapters.limited = agents {
        clients.second.tokenHash = hash "0";
        clients.third.tokenHash = hash "1";
      };
    }
    {
      clients.first = {
        device = "phone1";
        apps = "all";
        tokenHash = hash "0";
      };
      adapters.agent = agents {
        clients.first.tokenHash = hash "1";
        clients.second.tokenHash = hash "0";
      };
    }
    {
      adapters.a = agents { clients.b-c.tokenHash = hash "0"; };
      adapters.a-b = agents { clients.c.tokenHash = hash "1"; };
      adapters.d = agents {
        clients.a-b-c.tokenHash = hash "2";
        clients.b-c.tokenHash = hash "3";
      };
    }
  ])
  [
    {
      failed = [ ];
      clients = [ "let" ];
      unnamed = "${long} of agent, ${long} of limited";
      shared = null;
    }
    {
      failed = [ ];
      clients = [ "third" ];
      unnamed = null;
      shared = "first of agent, second of limited";
    }
    {
      failed = [ ];
      clients = [
        "agent-first"
        "first"
      ];
      unnamed = null;
      shared = "second of agent";
    }
    {
      failed = [ ];
      clients = [
        "a-b-c"
        "c"
        "d-b-c"
      ];
      unnamed = "b-c of a";
      shared = null;
    }
  ];
assert expect "a screenMcp that was off" (failed (machine {
  adapters.agent = {
    device = "phone1";
    screenMcp.enable = false;
  };
})) [ ];
assert expect "the call service's user, its command and its device"
  {
    inherit (answering.users.users.puppetroid-calls) isSystemUser group;
    adapters = lib.elem "puppetroid-calls" answering.users.groups.puppetroid-adapters.members;
    inherit ((json answering).adapters.calls) claims;
    device = (json answering).devices.phone1.calls;
    command = lib.any (p: p.name == "puppetroid-calls") answering.environment.systemPackages;
    socket = answering.systemd.sockets.puppetroid-calls-cli.socketConfig.ListenStream;
    failed = failed answering;
  }
  {
    isSystemUser = true;
    group = "puppetroid-calls";
    adapters = true;
    claims = [ "calls" ];
    device = true;
    command = true;
    socket = "/run/puppetroid-calls/cli.sock";
    failed = [ ];
  };
assert expect "the voice program's unit on a machine without the owner"
  {
    owner = talking.systemd.services ? puppetroid;
    inherit (talking.users.users.puppetroid-voice) group;
    declared = talking.users.groups ? agents;
    directory = {
      inherit (talking.systemd.tmpfiles.settings.puppetroid-voice."/run/puppetroid-voice".d)
        user
        group
        mode
        ;
    };
    inherit (talker)
      ExecStart
      LoadCredential
      User
      Group
      StateDirectory
      StateDirectoryMode
      UMask
      ReadWritePaths
      ProtectSystem
      CapabilityBoundingSet
      ;
    calls = lib.last talker.SystemCallFilter;
    failed = failed talking;
    evaluates = lib.isString talking.system.build.toplevel.drvPath;
  }
  {
    owner = false;
    group = "agents";
    declared = true;
    directory = {
      user = "puppetroid-voice";
      group = "agents";
      mode = "0750";
    };
    ExecStart =
      lib.concatMapStringsSep " " (arg: ''"${arg}"'') [
        "${invented}/bin/puppetroid-voice"
        "--calls"
        "http://phone.example:7443"
        "--socket"
        "/run/puppetroid-voice/agent.sock"
        "--state-dir"
        "/var/lib/puppetroid-voice"
        "--openai-stt"
        "http://10.0.0.1:8000"
        "--openai-tts"
        "http://10.0.0.1:8091"
      ]
      + " --token-file %d/token";
    LoadCredential = "token:/run/secrets/voice-token";
    User = "puppetroid-voice";
    Group = "agents";
    StateDirectory = "puppetroid-voice";
    StateDirectoryMode = "0700";
    UMask = "0007";
    ReadWritePaths = "/run/puppetroid-voice";
    ProtectSystem = "strict";
    CapabilityBoundingSet = "";
    calls = "mbind";
    failed = [ ];
    evaluates = true;
  };
assert expect
  "the voice program without a server of the OpenAI API, and the address of a server with a path"
  {
    plain =
      lib.hasInfix "--openai"
        (voice { }).systemd.services.puppetroid-voice.serviceConfig.ExecStart;
    path =
      (builtins.tryEval
        (voice { openai.stt = "http://10.0.0.1:8000/v1"; })
        .systemd.services.puppetroid-voice.serviceConfig.ExecStart
      ).success;
  }
  {
    plain = false;
    path = false;
  };
assert expect "the call service's unit"
  {
    inherit (answerer) requires;
    after = lib.elem "puppetroid.service" answerer.after;
    inherit (answerer.serviceConfig)
      ExecStart
      User
      StateDirectory
      StateDirectoryMode
      ProtectSystem
      CapabilityBoundingSet
      ;
  }
  {
    requires = [ "puppetroid.service" ];
    after = true;
    ExecStart = lib.concatMapStringsSep " " (arg: ''"${arg}"'') [
      "${invented}/bin/puppetroid-calls"
      "serve"
      "--listen"
      "10.0.0.1:7443"
      "--longest-call"
      "60"
      "--longest-taken"
      "1200"
      "--dials-per-day"
      "5"
      "--keep-recordings"
      "7"
      "--country"
      "+82"
      "--national-prefix"
      "0"
      "--others"
      "decline"
      "--never-dial"
      "+8260"
      "--never-dial"
      "+82505"
      "--client"
      "first=${hash "0"}"
      "--record"
      "first=off"
      "--client"
      "second=${hash "1"}"
      "--take"
      "second"
      "--dial"
      "second=listed"
      "--record"
      "second=both"
    ];
    User = "puppetroid-calls";
    StateDirectory = "puppetroid-calls";
    StateDirectoryMode = "0700";
    ProtectSystem = "strict";
    CapabilityBoundingSet = "";
  };
assert expect
  "the longest calls, the country, its national prefix, the calls of others, the dials of a day, the numbers that are never dialed, the days that a recording is kept, the rights to take and to dial and what is recorded, unless the host sets them"
  {
    inherit ((calls { }).puppetroid.adapters.calls.calls)
      longestCall
      longestTaken
      country
      nationalPrefix
      others
      dialsPerDay
      neverDial
      keepRecordings
      ;
    args = lib.elem "--never-dial" (
      lib.splitString "\"" (calls { }).systemd.services.puppetroid-calls.serviceConfig.ExecStart
    );
    prefixed = lib.elem "--national-prefix" (
      lib.splitString "\"" (calls { }).systemd.services.puppetroid-calls.serviceConfig.ExecStart
    );
    recorded = lib.elem "--record" (
      lib.splitString "\"" (calls { }).systemd.services.puppetroid-calls.serviceConfig.ExecStart
    );
    inherit ((calls { }).puppetroid.adapters.calls.calls.clients.first) take dial record;
  }
  {
    take = false;
    dial = "none";
    record = "sent";
    recorded = false;
    keepRecordings = 30;
    dialsPerDay = 20;
    neverDial = [ ];
    args = false;
    longestCall = 200;
    longestTaken = 3600;
    country = null;
    nationalPrefix = null;
    prefixed = false;
    others = "ring";
  };
assert expect "a call service that declines others without knowing its country"
  (failed (calls {
    others = "decline";
  }))
  [
    "puppetroid.adapters.calls.calls: others = \"decline\" would decline an allowed number that the phone shows in the national form, so set country, such as \"+82\"."
  ];
assert expect "a call service whose client dials, with and without its country"
  (map failed [
    (calls {
      clients.first.dial = "any";
      country = "+82";
    })
    (calls { clients.first.dial = "listed"; })
  ])
  [
    [ ]
    [
      "puppetroid.adapters.calls.calls: a client with dial calls only numbers of one country, so set country, such as \"+82\"."
    ]
  ];
assert expect "a call service whose country has no national prefix" (lib.hasInfix
  ''"--country" "+39" "--national-prefix" ""''
  (calls {
    country = "+39";
    nationalPrefix = "";
  }).systemd.services.puppetroid-calls.serviceConfig.ExecStart
) true;
assert expect "a call service with a national prefix, with and without its country"
  (map failed [
    (calls {
      country = "+1";
      nationalPrefix = "1";
    })
    (calls { nationalPrefix = "0"; })
    (calls { nationalPrefix = ""; })
  ])
  [
    [ ]
    [
      "puppetroid.adapters.calls.calls: nationalPrefix is the prefix of the numbers of one country, so set country, such as \"+82\"."
    ]
    [
      "puppetroid.adapters.calls.calls: nationalPrefix is the prefix of the numbers of one country, so set country, such as \"+82\"."
    ]
  ];
assert expect "a call service whose national prefix is no 0 to 3 digits"
  (map
    (
      nationalPrefix:
      (builtins.tryEval (
        builtins.deepSeq
          (calls {
            country = "+82";
            inherit nationalPrefix;
          }).puppetroid.adapters.calls.calls.nationalPrefix
          true
      )).success
    )
    [
      ""
      "0"
      "06"
      "810"
      "0000"
      "x"
      "+0"
      "0 "
    ]
  )
  [
    true
    true
    true
    true
    false
    false
    false
    false
  ];
assert expect "a call service that never dials what is no start of numbers with a country code"
  (map
    (
      start:
      (builtins.tryEval (
        builtins.deepSeq (calls { neverDial = [ start ]; }).puppetroid.adapters.calls.calls.neverDial true
      )).success
    )
    [
      "+8260"
      "+1"
      "8260"
      "+0"
      "+82 60"
      "+1234567890123456"
    ]
  )
  [
    true
    true
    false
    false
    false
    false
  ];
assert expect "a call service that records one of three things and keeps it for whole days"
  (map
    (
      settings:
      (builtins.tryEval (
        builtins.deepSeq (calls settings).systemd.services.puppetroid-calls.serviceConfig.ExecStart true
      )).success
    )
    [
      { clients.first.record = "both"; }
      { clients.first.record = "all"; }
      { keepRecordings = 0; }
    ]
  )
  [
    true
    false
    false
  ];
assert expect "a call service that serves others, with and without its country"
  (map failed [
    (calls {
      others = "serve";
      country = "+82";
    })
    (calls { others = "serve"; })
  ])
  [
    [ ]
    [
      "puppetroid.adapters.calls.calls: others = \"serve\" would show clients the call of a blocked number that the phone shows in the national form, so set country, such as \"+82\"."
    ]
  ];
assert expect "a call service without clients, without the claim, or beside chat"
  (map failed [
    (calls { clients = lib.mkForce { }; })
    (calls { clients.second.tokenHash = hash "0"; })
    (machine {
      adapters.calls = {
        device = "phone1";
        package = invented;
        calls = {
          enable = true;
          clients.first.tokenHash = hash "0";
        };
        chat = {
          enable = true;
          clients.first = {
            tokenHash = hash "1";
            send = "none";
          };
        };
      };
    })
  ])
  [
    [ "puppetroid.adapters.calls.calls.clients is empty, so the adapter would not start." ]
    [
      "Two clients in puppetroid.adapters.calls.calls.clients have the same tokenHash, so a token would not name one client."
    ]
    [
      "puppetroid.adapters.calls.calls: the service answers and ends calls, so the adapter needs claims = [ \"calls\" ]."
      "puppetroid.adapters.calls: calls runs the service puppetroid-calls, as chat does, so enable one of them."
    ]
  ];
assert expect "an adapter that still sets conversation"
  {
    inherit (renamed.puppetroid.adapters.invented) chat;
    inherit (renamed.systemd.services.puppetroid-invented.serviceConfig) ExecStart;
    warned = map (lib.hasInfix "`conversation' defined in") (renameWarnings renamed);
  }
  {
    inherit (served.puppetroid.adapters.invented) chat;
    inherit (unit.serviceConfig) ExecStart;
    warned = [ true ];
  };
assert expect "an adapter that sets chat" (renameWarnings served) [ ];
assert expect "the owner's hash key"
  (map (config: config.systemd.services.puppetroid.serviceConfig.LoadCredential) [
    plain
    (machine { audit.hashKeyFile = "/run/secrets/audit-hash-key"; })
  ])
  [
    [ ]
    [ "audit-hash-key:/run/secrets/audit-hash-key" ]
  ];
assert expect "the days and the bytes of the content of the audit"
  (map (config: (json config).audit) [
    plain
    (machine {
      audit = {
        contentDays = 7;
        pictureBytes = 10000000;
        outputBytes = 20000000;
      };
    })
  ])
  [
    {
      contentDays = 30;
      pictureBytes = 2000000000;
      outputBytes = 500000000;
    }
    {
      contentDays = 7;
      pictureBytes = 10000000;
      outputBytes = 20000000;
    }
  ];
assert expect "operators"
  {
    config = (json operated).operators;
    group = operated.users.groups.puppetroid-operators.members;
    acl = map (lib.hasSuffix "/bin/setfacl -m g:puppetroid-operators:rw /run/puppetroid/owner.sock") operated.systemd.services.puppetroid.serviceConfig.ExecStartPost;
    socket = operated.systemd.sockets.puppetroid-invented-cli.socketConfig;
    relay = {
      inherit (relay)
        ExecStart
        User
        StandardInput
        StandardOutput
        StateDirectory
        SyslogIdentifier
        ;
    };
    polkit = operated.security.polkit.enable;
  }
  {
    config = [ "alice" ];
    group = [ "alice" ];
    acl = [ true ];
    socket = {
      Accept = true;
      ListenStream = "/run/puppetroid-invented/cli.sock";
      SocketGroup = "puppetroid-operators";
      SocketMode = "0660";
    };
    relay = {
      ExecStart = lib.concatMapStringsSep " " (arg: ''"${arg}"'') [
        (lib.getExe operated.puppetroid.package)
        "adapter-cli"
        "serve"
        "${invented}/bin/puppetroid-invented"
      ];
      User = "puppetroid-invented";
      StandardInput = "socket";
      StandardOutput = "socket";
      StateDirectory = "puppetroid-invented";
      SyslogIdentifier = "puppetroid-invented-cli";
    };
    polkit = true;
  };
assert expect "no operators"
  {
    config = (json served).operators;
    units = lib.filter (lib.hasSuffix "-cli@") (lib.attrNames served.systemd.services);
    sockets = lib.filter (lib.hasPrefix "puppetroid") (lib.attrNames served.systemd.sockets);
    acl = served.systemd.services.puppetroid.serviceConfig ? ExecStartPost;
    polkit = served.security.polkit.enable;
  }
  {
    config = [ ];
    units = [ ];
    sockets = [ "puppetroid-invented-command" ];
    acl = false;
    polkit = false;
  };
assert expect "the commands of a service, which only the owner reaches"
  (
    let
      command = served.systemd.services."puppetroid-invented-command@".serviceConfig;
    in
    {
      socket = served.systemd.sockets.puppetroid-invented-command.socketConfig;
      inherit (command) ExecStart User StandardInput;
      sandboxed = command.ProtectSystem;
      without = lib.filter (lib.hasSuffix "-command") (lib.attrNames agent.systemd.sockets);
    }
  )
  {
    socket = {
      Accept = true;
      ListenStream = "/run/puppetroid-commands/invented.sock";
      SocketUser = "puppetroid";
      SocketMode = "0600";
    };
    ExecStart = lib.concatMapStringsSep " " (arg: ''"${arg}"'') [
      (lib.getExe served.puppetroid.package)
      "adapter-cli"
      "serve"
      "${invented}/bin/puppetroid-invented"
    ];
    User = "puppetroid-invented";
    StandardInput = "socket";
    sandboxed = "strict";
    without = [ ];
  };
assert expect "an operator who is an adapter's user"
  (failed (machine {
    operators = [ "puppetroid-texts" ];
    adapters.texts = {
      device = "phone1";
      user = "puppetroid-texts";
    };
  }))
  [
    "puppetroid.operators: puppetroid-texts is the user of adapter texts, and an adapter's user is no operator."
  ];
assert expect "the KakaoTalk adapter without and with files"
  (map
    (config: {
      grants = (json config).adapters.kakaotalk.grants or null;
      told = lib.hasInfix "--send-files" config.systemd.services.puppetroid-kakaotalk.serviceConfig.ExecStart;
      failed = failed config;
    })
    [
      kakaotalk
      (kakaotalkWith { sendFiles = true; })
    ]
  )
  [
    {
      grants = null;
      told = false;
      failed = [ ];
    }
    {
      grants.share = {
        app = "com.kakao.talk";
        tap = [ ];
        text = [ ];
      };
      told = true;
      failed = [ ];
    }
  ];
assert expect "files without a grant"
  (failed (sharing {
    chat.sendFiles = true;
  }))
  [
    "puppetroid.adapters.invented.chat.sendFiles: the adapter shares a file to the app of grants.share, which is not set."
  ];
assert expect "an adapter named like a command of the CLI"
  (failed (machine {
    adapters.shell.device = "phone1";
    adapters.owner.device = "phone1";
    adapters.messages.device = "phone1";
  }))
  [
    "puppetroid.adapters.owner: puppetroid-owner or one of its commands has this name already, so `puppetroid-owner owner` would not reach the adapter's CLI. Give the adapter another name."
    "puppetroid.adapters.shell: puppetroid-owner or one of its commands has this name already, so `puppetroid-owner shell` would not reach the adapter's CLI. Give the adapter another name."
  ];
assert expect "two adapters that claim one channel of a device"
  (failed (machine {
    adapters.first = {
      device = "phone1";
      claims = [ messenger ];
    };
    adapters.second = {
      device = "phone1";
      claims = [ messenger ];
    };
  }))
  [
    "puppetroid.adapters: first and second claim ${messenger} on device phone1, and only one adapter of a device may claim a channel."
  ];
assert expect "the KakaoTalk adapter's app, claim and package on an aarch64 host"
  {
    app = {
      inherit (kakaotalk.puppetroid.devices.phone1.apps."com.kakao.talk")
        state
        permissions
        notifications
        ;
    };
    inherit ((json kakaotalk).adapters.kakaotalk) claims;
    package = {
      inherit (kakaotalk.puppetroid.adapters.kakaotalk.package) name system;
    };
    failed = failed kakaotalk;
    evaluates = lib.isString kakaotalk.system.build.toplevel.drvPath;
  }
  {
    app = {
      state = "installed";
      permissions."android.permission.POST_NOTIFICATIONS" = "grant";
      notifications = true;
    };
    claims = [ "notifications/com.kakao.talk" ];
    package = {
      name = "puppetroid-kakaotalk-0.1.0";
      system = "aarch64-linux";
    };
    failed = [ ];
    evaluates = true;
  };
assert lib.assertMsg (passes claimed) "one claim on two devices fails evaluation";
assert lib.assertMsg (passes (machine {
  adapters.first = {
    device = "phone1";
    claims = [ messenger ];
  };
  adapters.second = {
    device = "phone1";
    claims = [ "notifications/com.example.contacts" ];
  };
})) "claims of two packages of one device fail evaluation";
assert lib.assertMsg (passes (machine {
  adapters.texts = {
    device = "phone1";
    requires.sms = true;
    claims = [ "sms" ];
  };
  adapters.reader = {
    device = "phone1";
    requires.sms = true;
  };
})) "a claim of sms beside a second reader of sms fails evaluation";
assert expect "the read requirement of a claim"
  {
    sms = {
      adapter = (json claimed).adapters.texts.requires.sms;
      device = (json claimed).devices.phone1.sms;
    };
    notifications = {
      adapter = (json claimed).adapters.watcher.requires.notifications;
      device = (json claimed).devices.phone2.notifications;
    };
  }
  {
    sms = {
      adapter = true;
      device = true;
    };
    notifications = {
      adapter = [ "com.example.messenger" ];
      device = [
        "com.example.contacts"
        "com.example.messenger"
      ];
    };
  };
assert expect "the claims in the owner's config"
  (lib.mapAttrs (_: a: a.claims) (json claimed).adapters)
  {
    texts = [ "sms" ];
    watcher = [ messenger ];
    agent = [
      "calls"
      "notifications/com.example.contacts"
      "sms"
    ];
    reader = [ ];
  };
assert lib.assertMsg (fails (machine {
  adapters.agent = {
    device = "phone1";
    requires.calls = false;
    claims = [ "calls" ];
  };
})) "a claim of calls beside requires.calls = false passes evaluation";
assert lib.assertMsg (
  !(builtins.tryEval (
    builtins.deepSeq
      (machine {
        adapters.agent = {
          device = "phone1";
          claims = [ "mail" ];
        };
      }).puppetroid.adapters.agent.claims
      true
  )).success
) "a claim of mail passes the type of claims";
assert expect "an adapter's file without macros, beside the options that it replaces"
  (json (
    stated ''
      app = "com.example.contacts"
      claims = ["notifications", "sms", "calls"]
    '' { }
  )).adapters.agent
  (json (machine {
    adapters.agent = {
      device = "phone1";
      claims = [
        "notifications/com.example.contacts"
        "sms"
        "calls"
      ];
      requires.apps."com.example.contacts".state = "installed";
    };
  })).adapters.agent;
assert expect "the file of an adapter that knows no app"
  (removeAttrs (json (stated ''claims = ["sms"]'' { })).adapters.agent [ "requires" ])
  {
    device = "phone1";
    user = "puppetroid-agent";
    claims = [ "sms" ];
  };
assert expect "the grants of a file" (json (stated macros { })).adapters.agent.grants {
  fetch = {
    app = "com.example.messenger";
    tap = [ "progress" ];
    text = [ ];
  };
  send = {
    app = "com.example.messenger";
    tap = [ "submit_button" ];
    text = [ "message" ];
  };
};
assert expect "grants without a file"
  (json (machine {
    adapters.agent = {
      device = "phone1";
      grants.fetch = {
        app = "com.example.messenger";
        tap = [ "progress" ];
      };
    };
  })).adapters.agent.grants
  { inherit ((json (stated macros { })).adapters.agent.grants) fetch; };
assert expect "a file beside options that the host sets"
  (
    let
      agent =
        (json (
          stated macros {
            claims = [ "sms" ];
            grants.fetch.tap = [
              "open"
              "progress"
            ];
            requires.apps."com.example.messenger".permissions."android.permission.CAMERA" = "deny";
          }
        )).adapters.agent;
    in
    {
      inherit (agent) claims;
      inherit (agent.grants.fetch) tap;
      inherit (agent.requires) apps permissions;
    }
  )
  {
    claims = [
      messenger
      "sms"
    ];
    tap = [
      "open"
      "progress"
    ];
    apps."com.example.messenger".state = "installed";
    permissions."com.example.messenger"."android.permission.CAMERA" = "deny";
  };
assert lib.assertMsg (fails (
  stated macros {
    requires.apps."com.example.messenger".state = "disabled";
  }
)) "a file's app beside another state for it passes evaluation";
assert expect "a file with an unknown key, a value of the wrong type, or an ID with its app"
  (map (toml: fails (stated toml { })) [
    macros
    ''permissions = ["android.permission.CAMERA"]''
    ''
      app = "com.example.messenger"
      [macro.fetch]
      press = ["progress"]
    ''
    ''claims = ["notifications/com.example.messenger"]''
    ''app = "com.example messenger"''
    ''
      app = "com.example.messenger"
      [macro.fetch]
      tap = "progress"
    ''
    ''
      app = "com.example.messenger"
      [macro.fetch]
      tap = ["com.example.messenger:id/progress"]
    ''
  ])
  [
    false
    true
    true
    true
    true
    true
    true
  ];
assert expect "a file with notifications or a macro and without app"
  (map (toml: failed (stated toml { })) [
    macros
    ''claims = ["sms", "notifications"]''
    ''
      claims = ["notifications"]
      [macro.fetch]
      [macro.send]
    ''
  ])
  [
    [ ]
    [ "puppetroid.adapters.agent.rights: the file has to set app for claims.notifications." ]
    [
      "puppetroid.adapters.agent.rights: the file has to set app for claims.notifications, macro.fetch, macro.send."
    ]
  ];
assert expect "grants beside the whole screen" (failed (stated macros { requires.screen = true; }))
  [
    "puppetroid.adapters.agent.grants: requires.screen gives the whole screen, so the grants fetch, send would limit nothing. Remove one of the two."
  ];
runCommand "puppetroid-module-eval" { } "touch $out"
