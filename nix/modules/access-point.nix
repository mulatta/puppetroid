{
  config,
  lib,
  pkgs,
  ...
}:
let
  inherit (lib) mkOption types;
  cfg = config.puppetroid;
  ap = cfg.accessPoint;
  label = "access_point";
  secretFile = types.pathWith {
    inStore = false;
    absolute = true;
  };
in
{
  options.puppetroid.accessPoint = {
    enable = lib.mkEnableOption ''
      a Wi-Fi access point for one declared phone. The phone also keeps its
      mobile data, the networks that a person saved, and the networks that
      its other `wifi` labels name.
      hostapd, systemd-networkd, dnsmasq, and an nftables table run the access
      point, not the owner: the owner parses what the phone sends, so it gets
      no network capability, and it only reads the SSID and passphrase as
      credentials. It needs {option}`puppetroid.enable`,
      {option}`networking.firewall.enable`, and
      {option}`networking.nftables.enable`, or evaluation fails
    '';
    device = mkOption {
      type = types.str;
      example = "phone1";
      description = ''
        The declared device that joins the access point. It names a device
        that this machine declares, or evaluation fails. The module declares
        `wifi.${label}` for it, with `security = "wpa2"` and the SSID and
        passphrase from {option}`ssidFile` and {option}`passphraseFile`.
      '';
    };
    interface = mkOption {
      type = types.str;
      example = "wlan0";
      description = "The Wi-Fi interface that becomes the access point.";
    };
    uplink = mkOption {
      type = types.str;
      example = "eth0";
      description = ''
        The interface that the phone's traffic leaves through, behind this
        host's address. The host forwards nothing else: not from the phone to
        another interface, and not between any other two interfaces.
      '';
    };
    address = mkOption {
      type = types.str;
      default = "10.203.0.1/24";
      description = ''
        The address of this host on the access point, with its prefix length.
        The phone gets its address from the rest of that network, and this
        address as its router and resolver.
      '';
    };
    countryCode = mkOption {
      type = types.str;
      example = "US";
      description = "The regulatory domain that the access point runs under.";
    };
    channel = mkOption {
      type = types.enum [
        36
        40
        44
        48
        149
        153
        157
        161
        165
      ];
      example = 36;
      description = ''
        The 5 GHz channel, 20 MHz wide. The list holds the channels outside the
        radar bands. Check that {option}`countryCode` allows the one chosen.
      '';
    };
    ssidFile = mkOption {
      type = secretFile;
      example = "/run/secrets/puppetroid-ap/ssid";
      description = ''
        A file outside the store that holds the SSID. hostapd reads it, and
        the owner gets it as the credential `wifi-<device>-${label}-ssid`,
        the way it gets any `wifi` label, so the SSID is named once.
      '';
    };
    passphraseFile = mkOption {
      type = secretFile;
      example = "/run/secrets/puppetroid-ap/passphrase";
      description = ''
        A file outside the store that holds the WPA2 passphrase, 8 to 63
        characters. hostapd reads it, and the owner gets it as the credential
        `wifi-<device>-${label}-psk`, the way it gets any `wifi` label, so
        the passphrase is named once. The passphrase is what identifies the
        phone, since a phone that randomizes its MAC address has no other
        stable identity.
      '';
    };
    resolvers = mkOption {
      type = types.nonEmptyListOf types.str;
      default = [
        "1.1.1.1"
        "8.8.8.8"
      ];
      description = ''
        The resolvers that dnsmasq forwards the phone's queries to. They are named
        here and not taken from the host, whose own resolvers may answer for
        private zones.
      '';
    };
    logQueries = mkOption {
      type = types.bool;
      default = false;
      description = ''
        `true` writes each DNS query of the phone and its answer to the journal
        of `dnsmasq.service`. The connection log holds addresses only, and this
        gives the names that go with them.
      '';
    };
  };

  config = lib.mkIf ap.enable {
    assertions = [
      {
        assertion = cfg.enable;
        message = "puppetroid.accessPoint: needs puppetroid.enable, whose owner tells the phone to join it.";
      }
      {
        assertion = config.networking.firewall.enable && config.networking.nftables.enable;
        message = "puppetroid.accessPoint filters the phone with nftables rules, which need networking.firewall and networking.nftables.";
      }
    ];

    puppetroid.devices.${ap.device}.wifi.${label} = {
      security = "wpa2";
      inherit (ap) ssidFile passphraseFile;
    };

    hardware.wirelessRegulatoryDatabase = true;

    services.hostapd = {
      enable = true;
      radios.${ap.interface} = {
        band = "5g";
        inherit (ap) channel countryCode;
        wifi4.capabilities = [ ];
        networks.${ap.interface} = {
          # nixpkgs writes this option to the store, so the script below appends the SSID that counts.
          ssid = "unset";
          dynamicConfigScripts."30-ssid" = pkgs.writeShellScript "puppetroid-ap-ssid" ''
            printf 'ssid=%s\n' "$(cat ${lib.escapeShellArg ap.ssidFile})" >> "$1"
          '';
          authentication = {
            mode = "wpa2-sha1";
            wpaPasswordFile = ap.passphraseFile;
            pairwiseCiphers = [ "CCMP" ];
            enableRecommendedPairwiseCiphers = false;
          };
          settings.max_num_sta = 1;
        };
      };
    };

    systemd.network.enable = true;
    systemd.network.networks."40-${ap.interface}" = {
      matchConfig.Name = ap.interface;
      address = [ ap.address ];
      linkConfig.RequiredForOnline = "no";
      networkConfig = {
        DHCPServer = true;
        ConfigureWithoutCarrier = true;
        LinkLocalAddressing = "no";
        IPv6AcceptRA = false;
      };
      dhcpServerConfig.DNS = "_server_address";
    };

    services.dnsmasq = {
      enable = true;
      resolveLocalQueries = false;
      settings = {
        inherit (ap) interface;
        except-interface = "lo";
        bind-dynamic = true;
        no-resolv = true;
        no-hosts = true;
        server = ap.resolvers;
        log-queries = ap.logQueries;
      };
    };

    boot.kernel.sysctl."net.ipv4.ip_forward" = 1;

    networking.firewall.interfaces.${ap.interface} = {
      allowedTCPPorts = [ 53 ];
      allowedUDPPorts = [
        53
        67
      ];
    };

    networking.nftables.tables.puppetroid-access-point = {
      family = "inet";
      content = ''
        set private {
          type ipv4_addr
          flags interval
          elements = {
            0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16,
            172.16.0.0/12, 192.168.0.0/16, 224.0.0.0/3
          }
        }

        set logged {
          type ipv4_addr . inet_proto . inet_service
          size 65535
          flags dynamic,timeout
          timeout 1h
        }

        chain input {
          type filter hook input priority -5; policy accept;
          iifname != "${ap.interface}" accept
          udp dport { 53, 67 } accept
          tcp dport 53 accept
          drop
        }

        chain forward {
          type filter hook forward priority -5; policy drop;
          ct state vmap { established : accept, related : accept, invalid : drop }
          iifname "${ap.interface}" oifname "${ap.uplink}" ip daddr != @private jump egress
        }

        chain egress {
          meta l4proto { tcp, udp } ip daddr . meta l4proto . th dport != @logged limit rate 20/second add @logged { ip daddr . meta l4proto . th dport } log level info prefix "puppetroid-ap new: "
          meta l4proto != { tcp, udp } limit rate 1/second log level info prefix "puppetroid-ap new: "
          accept
        }

        chain postrouting {
          type nat hook postrouting priority srcnat; policy accept;
          iifname "${ap.interface}" oifname "${ap.uplink}" masquerade
        }
      '';
    };
  };
}
