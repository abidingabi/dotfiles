{ pkgs, inputs, ... }:

{
  imports = [
    # ../services/home/email.nix
    # ../services/home/syncthing.nix

    # ../services/nixos/restic.nix
    # ../services/nixos/tailscale.nix

    ../services/nixos/gui/home/fonts.nix

    # ../applications/home/beets.nix
    ../applications/home/cli-apps.nix
    # ../applications/home/direnv.nix
    ../applications/home/emacs/emacs.nix
    ../applications/home/fish.nix
    ../applications/home/git.nix

    ../applications/home/kitty.nix
  ];

  nix.package = pkgs.lix;
  nix.settings.experimental-features = "nix-command flakes";
  system.stateVersion = 6;
  nixpkgs.hostPlatform = "aarch64-darwin";
  nixpkgs.config.allowUnfree = true;

  networking.hostName = "magnolia";
  networking.computerName = "magnolia";

  users.users.abi = {
    home = "/Users/abi";
  };
  home-manager.users.abi = {
    home.stateVersion = "25.11";
  };

  system.primaryUser = "abi";

  # various system config
  security.pam.services.sudo_local.touchIdAuth = true;

  system.defaults = {
    # dock settings
    # manually disable: "Show suggested and recent apps in the dock"
    # 
    # manually run:
    # defaults write com.apple.dock size-immutable -bool true && killall Dock
    # when dock resized to a pleasing size
    dock = {
      autohide = false;
      persistent-apps = [
        { app = "/Applications/Firefox.app"; }
        { app = "/Users/abi/Applications/Home Manager Apps/Kitty.app"; }
        { app = "/System/Applications/Preview.app"; }
        { app = "/Users/abi/Applications/Home Manager Apps/Emacs.app"; }
        { app = "/Applications/Visual Studio Code.app"; }
        { app = "/Applications/Discord.app"; }
      ] ;
    };

    # finder settings
    finder = {
      "AppleShowAllFiles" = true;
      "_FXShowPosixPathInTitle" = true;
    };
  };

  # figure out how to configure
  # keyboard layout: colemak/us
  # remap caps lock to escape
  # show bluetooth, weather in menu bar
  # require password after display is turned off: immediately
  # set max battery charge to 80%
  # enable clipboard manager
  # always show scrollbars
  # install backblaze
  # add /opt/homebrew to fish path
  # disable "automatically adjust brightness"
  # disable "Correct spelling automatically"
  # disable "Capitalize words automatically"
  # disable "Automatically rearrange Spaces based on most recent use"
  # disable "Drag windows to top of screen to enter Mission Control"

  # services
  programs.fish.enable = true;

  homebrew = {
    enable = true;

    # gui apps
    casks = [
      "firefox"
      "discord"
      "tailscale-app"
      "visual-studio-code"
      "steam"
    ];
  };
}
