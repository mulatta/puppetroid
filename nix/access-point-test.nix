{
  pkgs,
  module,
}:
let
  ssid = "puppetroid-ap-test";
  passphrase = "a passphrase for the test";
  supplicant = pkgs.writeText "supplicant.conf" ''
    network={
      ssid="${ssid}"
      psk="${passphrase}"
    }
  '';
  lease = pkgs.writeShellScript "lease" ''
    [ "$1" = bound ] || exit 0
    ip address add "$ip/$mask" dev "$interface"
    ip route add default via "$router"
    echo "$dns" > /run/lease-dns
  '';
  site = {
    services.nginx = {
      enable = true;
      virtualHosts.default = {
        default = true;
        locations."/".return = "200 $remote_addr";
      };
    };
    networking.firewall.allowedTCPPorts = [ 80 ];
  };
in
pkgs.testers.runNixOSTest {
  name = "puppetroid-access-point";

  nodes.ap = {
    imports = [ module ];

    virtualisation.vlans = [
      1
      2
    ];
    boot.kernelModules = [ "mac80211_hwsim" ];
    boot.extraModprobeConfig = "options mac80211_hwsim radios=3";
    networking.useNetworkd = true;
    networking.nftables.enable = true;
    networking.interfaces.eth1.ipv4.addresses = [
      {
        address = "203.0.113.1";
        prefixLength = 24;
      }
    ];
    networking.interfaces.eth2.ipv4.addresses = [
      {
        address = "198.51.100.1";
        prefixLength = 24;
      }
    ];
    services.openssh.enable = true;
    environment.systemPackages = [
      pkgs.dnsutils
      pkgs.iw
      pkgs.wpa_supplicant
    ];

    environment.etc."puppetroid-ap/ssid".text = ssid;
    environment.etc."puppetroid-ap/passphrase".text = passphrase;

    puppetroid = {
      enable = true;
      devices.phone1 = { };
      accessPoint = {
        enable = true;
        device = "phone1";
        interface = "wlan0";
        uplink = "eth1";
        countryCode = "US";
        channel = 36;
        ssidFile = "/etc/puppetroid-ap/ssid";
        passphraseFile = "/etc/puppetroid-ap/passphrase";
        resolvers = [ "203.0.113.2" ];
        logQueries = true;
      };
    };
  };

  nodes.internet = {
    imports = [ site ];
    networking.interfaces.eth1.ipv4.addresses = [
      {
        address = "203.0.113.2";
        prefixLength = 24;
      }
    ];
    networking.interfaces.eth1.ipv4.routes = [
      {
        address = "198.51.100.0";
        prefixLength = 24;
        via = "203.0.113.1";
      }
    ];
    networking.firewall.allowedUDPPorts = [ 53 ];
    services.dnsmasq = {
      enable = true;
      resolveLocalQueries = false;
      settings = {
        no-resolv = true;
        address = "/shop.example/203.0.113.2";
      };
    };
  };

  nodes.mesh = {
    imports = [ site ];
    virtualisation.vlans = [ 2 ];
    networking.interfaces.eth1.ipv4 = {
      addresses = [
        {
          address = "198.51.100.2";
          prefixLength = 24;
        }
      ];
      routes = [
        {
          address = "10.203.0.0";
          prefixLength = 24;
          via = "198.51.100.1";
        }
        {
          address = "203.0.113.0";
          prefixLength = 24;
          via = "198.51.100.1";
        }
      ];
    };
  };

  testScript =
    { nodes, ... }:
    let
      lan = nodes.internet.networking.primaryIPAddress;
    in
    ''
      def join(name, device):
          phy = ap.succeed(f"cat /sys/class/net/{device}/phy80211/name").strip()
          ap.succeed(
              f"ip netns add {name}",
              f"iw phy {phy} set netns name {name}",
              f"systemd-run --unit={name} -p NetworkNamespacePath=/run/netns/{name} "
              f"wpa_supplicant -i {device} -c ${supplicant}",
          )

      def connected(name):
          return f"journalctl -u {name} | grep CTRL-EVENT-CONNECTED"

      def phone(command):
          return f"ip netns exec phone {command}"

      def get(address):
          return f"curl -sf --max-time 5 http://{address}/"

      def opens(address, port):
          return f"timeout 5 bash -c '</dev/tcp/{address}/{port}'"

      start_all()
      ap.wait_for_unit("hostapd.service")
      ap.wait_for_unit("dnsmasq.service")
      ap.wait_for_unit("sshd.service")
      ap.wait_for_unit("puppetroid.service")
      internet.wait_for_unit("nginx.service")
      internet.wait_for_unit("dnsmasq.service")
      mesh.wait_for_unit("nginx.service")

      with subtest("the owner holds the SSID and passphrase as credentials"):
          credentials = "/run/credentials/puppetroid.service"
          assert ap.succeed(f"cat {credentials}/wifi-phone1-access_point-ssid") == "${ssid}"
          assert ap.succeed(f"cat {credentials}/wifi-phone1-access_point-psk") == "${passphrase}"

      with subtest("the phone joins with the SSID and passphrase of the secret files and gets an address"):
          join("phone", "wlan1")
          ap.wait_until_succeeds(connected("phone"), timeout=120)
          ap.succeed(phone("${pkgs.busybox}/bin/udhcpc -i wlan1 -f -n -q -t 10 -s ${lease}"))
          ap.succeed(phone("ip -4 -o address show wlan1") + " | grep -F 'inet 10.203.0.'")
          dns = ap.succeed("cat /run/lease-dns").strip()
          assert dns == "10.203.0.1", f"the lease names {dns!r} as the resolver"

      with subtest("the access point answers DNS and logs the query"):
          answer = ap.succeed(phone("dig +short shop.example @10.203.0.1")).strip()
          assert answer == "203.0.113.2", answer
          ap.wait_until_succeeds("journalctl -u dnsmasq | grep 'query\\[A\\] shop.example from 10.203.0.'")

      with subtest("the internet sees the phone behind the uplink address"):
          source = ap.succeed(phone(get("203.0.113.2")))
          assert source == "203.0.113.1", source

      with subtest("a destination is logged on its first connection only"):
          line = "puppetroid-ap new: .*DST=203.0.113.2 .*PROTO=TCP .*DPT=80 "
          ap.wait_until_succeeds(f"journalctl -k | grep '{line}'")
          ap.succeed(phone(get("203.0.113.2")))
          count = int(ap.succeed(f"dmesg | grep -c '{line}'"))
          assert count == 1, f"{count} lines for two connections to one destination"

      with subtest("the phone reaches none of the host's own services"):
          internet.succeed(opens("203.0.113.1", 22))
          ap.fail(phone(opens("10.203.0.1", 22)))
          ap.fail(phone(opens("203.0.113.1", 22)))
          ap.fail(phone("ping -c 1 -W 2 10.203.0.1"))

      with subtest("the phone reaches no private address behind the uplink"):
          ap.succeed(get("${lan}"))
          ap.fail(phone(get("${lan}")))

      with subtest("the phone leaves through the uplink only"):
          ap.succeed(get("198.51.100.2"))
          ap.fail(phone(get("198.51.100.2")))

      with subtest("the host forwards for nobody else"):
          mesh.fail(get("203.0.113.2"))

      with subtest("a second station is turned away while the phone is connected"):
          join("intruder", "wlan2")
          ap.wait_until_succeeds(
              "journalctl -u intruder | grep 'CTRL-EVENT-AUTH-REJECT.*status_code=17'", timeout=120
          )
          ap.fail(connected("intruder"))
          ap.succeed(phone(get("203.0.113.2")))
          stations = ap.succeed("hostapd_cli -i wlan0 list_sta").split()
          assert len(stations) == 1, stations
    '';
}
