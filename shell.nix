{pkgs ? import <nixpkgs> {}}:
pkgs.mkShell {
  packages = with pkgs;
     [go redis gnumake curl kubectl kind jq yq-go
      (python3.withPackages (ps: lib.optionals (builtins.getEnv "DOCS" == "1")
        [ps.python-docx ps.python-pptx ps.pillow]))]
    ++ pkgs.lib.optionals (builtins.getEnv "DOCS" == "1") [pkgs.libreoffice pkgs.poppler-utils]
    ++ pkgs.lib.optional (builtins.getEnv "LOAD_TEST" == "1") pkgs.python3Packages.locust
    ++ pkgs.lib.optional (builtins.getEnv "AB_TEST" == "1") pkgs.apacheHttpd;
}
