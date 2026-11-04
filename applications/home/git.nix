{ pkgs, ... }:

{
  home-manager.users.abi = {
    programs.git = {
      enable = true;
      lfs.enable = true;

      ignores = [ ".DS_Store" ];

      settings = {
        user = {
          name = "Abigail Goz";
          email = "abigail@dogbuilt.net";
        };

        aliases = {
          pushf = "push --force-with-lease";
        };

        merge.ff = "only";
        branch.autosetuprebase = "always";
        pull.rebase = true;
        rebase = {
          autoStash = true;
          autosquash = true;
        };

        init.defaultBranch = "main";

        github.user = "abidingabi";
      };
    };
  };
}
