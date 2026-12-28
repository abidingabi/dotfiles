{ pkgs, ... }:

let
  port = 4002;
  appDir = "${../../beancount-entry}";
  repoDir = "/var/lib/beancount-entry/ledger";
  pythonEnv = pkgs.python3.withPackages (ps: [
    ps.fastapi
    ps.uvicorn
    ps.beancount
    ps.jinja2
    ps.python-multipart
    ps.pillow
  ]);
in
{
  users.users.beancount = {
    isSystemUser = true;
    group = "beancount";
    home = "/var/lib/beancount-entry";
    createHome = true;
  };
  users.groups.beancount = { };

  systemd.services.beancount-entry = {
    description = "Beancount mobile transaction entry web app";
    wantedBy = [ "multi-user.target" ];
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];
    path = [
      pkgs.git
      pkgs.openssh
    ];
    environment = {
      BEAN_REPO_DIR = repoDir;
      BEAN_LEDGER_PATH = "${repoDir}/main.beancount";
      BEAN_TARGET_FILE = "${repoDir}/web-entries.beancount";
      BEAN_DEFAULT_CURRENCY = "USD";
    };
    serviceConfig = {
      User = "beancount";
      Group = "beancount";
      WorkingDirectory = appDir;
      ExecStart = "${pythonEnv}/bin/uvicorn app:app --host 127.0.0.1 --port ${toString port}";
      Restart = "on-failure";
    };
  };

  # Generate hash on lily with: caddy hash-password
  # Put BEANCOUNT_BASIC_AUTH_HASH='<bcrypt-hash>' in /etc/secrets/beancount-caddy.env
  services.caddy.environmentFile = "/etc/secrets/beancount-caddy.env";
  services.caddy.extraConfig = ''
    http://transactions.priv.dogbuilt.net {
      encode zstd gzip
      basic_auth {
        abi {$BEANCOUNT_BASIC_AUTH_HASH}
      }
      reverse_proxy 127.0.0.1:${toString port}
    }
  '';
}
