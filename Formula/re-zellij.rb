class ReZellij < Formula
  desc "Restore Zellij panes with their Claude Code conversations"
  homepage "https://github.com/sandyrsi/re-zellij"
  url "https://github.com/sandyrsi/re-zellij.git",
      revision: "2db8e5af6a2d60c2620a193c3308631449c621e5"
  version "0.3.0"
  license "MIT"

  depends_on "python@3.14"
  depends_on "zellij"

  def install
    libexec.install "src/re_zellij"
    (bin/"re-zellij").write <<~PYTHON
      #!#{Formula["python@3.14"].opt_bin}/python3.14 -I
      import sys
      sys.path.insert(0, "#{libexec}")
      from re_zellij.cli import main
      main()
    PYTHON
    chmod 0755, bin/"re-zellij"
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/re-zellij --version")
    assert_match "snapshot", shell_output("#{bin}/re-zellij --help")
  end
end
