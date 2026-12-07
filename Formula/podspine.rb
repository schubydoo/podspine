# Homebrew formula for the signed standalone podspine binary.
#
#   brew install schubydoo/podspine/podspine
#
# Covers the published macOS (arm64 + Intel) and Linux (amd64 + arm64) binaries.
# Windows installs via the Scoop bucket. Version + checksums are auto-bumped per
# release by packaging-bump.yml from the release checksums.txt.
class Podspine < Formula
  desc "Self-hosted server that turns audiobooks into per-chapter podcast feeds"
  homepage "https://github.com/schubydoo/podspine"
  version "1.9.2"
  license "AGPL-3.0-only"

  # Podspine shells out to ffmpeg/ffprobe at runtime.
  depends_on "ffmpeg"

  on_macos do
    on_arm do
      url "https://github.com/schubydoo/podspine/releases/download/v1.9.2/podspine-v1.9.2-darwin-arm64"
      sha256 "5db73a52fcc80ce7f99a7d7a8ed21cfd059fca562b99bf3329aad373b37421a3"
    end
    on_intel do
      url "https://github.com/schubydoo/podspine/releases/download/v1.9.2/podspine-v1.9.2-darwin-amd64"
      sha256 "6fe036e64bb4ad1eea4f686025c135269c242da1ec2bb0bbc27240de18e47cd6"
    end
  end

  on_linux do
    on_intel do
      url "https://github.com/schubydoo/podspine/releases/download/v1.9.2/podspine-v1.9.2-linux-amd64"
      sha256 "d256f61b1fac1f06112ee958b11c918d46e9f0ba342391509588e699abcf3cfc"
    end
    on_arm do
      url "https://github.com/schubydoo/podspine/releases/download/v1.9.2/podspine-v1.9.2-linux-arm64"
      sha256 "e3b727babb1aa37cb7692aee1d26c493e878e551101ac6695a79bd9c68aa3d1d"
    end
  end

  def install
    # The release asset downloads under its versioned name; install it as `podspine`.
    bin.install Dir["podspine-*"].first => "podspine"
  end

  test do
    # `--help` (not `--version`): the pinned release may predate the --version flag,
    # so assert the binary runs and identifies itself rather than a version string.
    assert_match "podspine", shell_output("#{bin}/podspine --help")
  end
end
