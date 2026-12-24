#!/bin/bash

# KTN-Linter Universal Installer
# Installs ktn-linter from the public distribution repository releases.
# Can be used on any Go project.

set -euo pipefail

# The binaries are distributed from a public mirror; the source repository is
# private, so no fallback to a source build is possible here.
REPO="${KTN_REPO:-kodflow/ktn}"
BINARY_NAME="ktn-linter"
VERSION="${KTN_VERSION:-latest}"
# KTN_BASE_URL, when set, is the COMPLETE address of a directory holding the
# release's archive, checksums.txt, checksums.txt.sig and checksums.txt.sshsig
# — a customer's own mirror, for a host with no route to github.com. It replaces the
# GitHub release URL and the `latest` lookup alike: nothing is asked of
# github.com. It changes WHERE the files come from, never what is checked:
# https only, the signature against RELEASE_ANCHOR and the sha256, exactly as
# for a GitHub release — a mirror holds no key, so it cannot forge either.
BASE_URL_OVERRIDE="${KTN_BASE_URL:-}"
# KTN_INSTALL_DIR, when set, replaces the /usr/local/bin then ~/.local/bin
# choice below: it installs into a private directory even where /usr/local/bin
# is writable.
CHECKSUM_FILE="checksums.txt"
SIGNATURE_FILE="${CHECKSUM_FILE}.sig"
# The same key's signature of the same file in OpenSSH's format, for a machine
# whose openssl cannot do ed25519 and whose ssh-keygen can: a Mac as shipped.
SSH_SIGNATURE_FILE="${CHECKSUM_FILE}.sshsig"
# What the release key says it signed. A signature it made for another use
# carries another namespace and is refused.
SSH_NAMESPACE="ktn-linter-release"

# The RELEASE anchor: the ed25519 public key that signs every release's
# checksums.txt, base64 without padding, exactly the repository variable
# KTN_RELEASE_ANCHOR. It is public, and it is
# NOT the licence anchor. It lives here, in clear, because checksums.txt is
# downloaded from the same origin as the archive: whoever can replace one can
# regenerate the other, and only this key, which they do not hold, tells the
# two cases apart. A rotation of the release key (make license-keys) must
# update this line in the same change, or every new install refuses.
RELEASE_ANCHOR="5I8tBkzUovnmxzhCoW4u669uGMIJkmAF7oh+TBuT9pA"
# The same 32 bytes spelled as an SSH public key; a rotation updates both lines
# (make license-keys prints them).
RELEASE_ANCHOR_SSH="AAAAC3NzaC1lZDI1NTE5AAAAIOSPLQZM1KL55sc4QqFuLuuvbhjCCZJgBe6Ifkwbk/aQ"

# Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo -e "${BLUE}╔════════════════════════════════════════╗${NC}"
echo -e "${BLUE}║   KTN-Linter Universal Installer      ║${NC}"
echo -e "${BLUE}╚════════════════════════════════════════╝${NC}"
echo ""

die() {
    echo -e "${RED}❌ $1${NC}" >&2
    exit 1
}

# ─────────────────────────────────────────────────────────────
# Platform detection
#
# Release assets are named `ktn-linter_<os>_<arch>.<ext>` (underscores, and an
# archive rather than a bare binary). Any other convention resolves to nothing.
# ─────────────────────────────────────────────────────────────
OS=$(uname -s | tr '[:upper:]' '[:lower:]')
ARCH=$(uname -m)

case "$ARCH" in
    x86_64|amd64)   ARCH="amd64" ;;
    aarch64|arm64)  ARCH="arm64" ;;
    *)              die "Unsupported architecture: $ARCH" ;;
esac

case "$OS" in
    linux|darwin)
        ARCHIVE_EXT="tar.gz"
        ;;
    msys*|mingw*|cygwin*|windows*)
        OS="windows"
        ARCHIVE_EXT="zip"
        BINARY_NAME="ktn-linter.exe"
        ;;
    *)
        die "Unsupported OS: $OS"
        ;;
esac

# Only linux/darwin ship an arm64 build; fail before downloading a 404 page.
if [ "$OS" = "windows" ] && [ "$ARCH" != "amd64" ]; then
    die "Unsupported platform: ${OS}/${ARCH}"
fi

ASSET_NAME="ktn-linter_${OS}_${ARCH}.${ARCHIVE_EXT}"

echo -e "${YELLOW}📦 Platform: ${OS}/${ARCH} (${ASSET_NAME})${NC}"

# ─────────────────────────────────────────────────────────────
# Signature tooling — resolved before anything is downloaded, so a machine that
# cannot verify learns it before it fetches an archive it will refuse.
#
# Same method as ktn_resolve_openssl in the release scripts, inlined because
# this script runs on its own, piped from curl: try every candidate
# with a REAL ed25519 round trip rather than reading a version string. macOS
# ships LibreSSL as /usr/bin/openssl, and LibreSSL 3.3 cannot `pkeyutl -rawin`.
# ─────────────────────────────────────────────────────────────
resolve_openssl() {
    local candidate probe
    probe="$(mktemp -d)" || return 1
    printf 'x' > "$probe/m"
    for candidate in "${OPENSSL:-}" "$(command -v openssl 2>/dev/null || true)" \
        /opt/homebrew/opt/openssl@3/bin/openssl /usr/local/opt/openssl@3/bin/openssl \
        /opt/homebrew/bin/openssl /usr/local/bin/openssl /opt/local/bin/openssl; do
        [ -n "$candidate" ] && [ -x "$candidate" ] || continue
        # The message is a FILE: OpenSSL 3 refuses `-rawin` from stdin.
        if "$candidate" genpkey -algorithm ed25519 -out "$probe/k.pem" >/dev/null 2>&1 &&
            "$candidate" pkeyutl -sign -inkey "$probe/k.pem" -rawin -in "$probe/m" -out "$probe/s" >/dev/null 2>&1 &&
            "$candidate" pkey -in "$probe/k.pem" -pubout -out "$probe/p.pem" >/dev/null 2>&1 &&
            "$candidate" pkeyutl -verify -pubin -inkey "$probe/p.pem" -rawin -in "$probe/m" -sigfile "$probe/s" >/dev/null 2>&1; then
            OPENSSL="$candidate"
            rm -rf "$probe"
            return 0
        fi
    done
    rm -rf "$probe"
    return 1
}

# ssh-keygen verifies signatures since OpenSSH 8.1 (macOS 10.15.4). Same proof as
# above, a real round trip: an older one, or one that cannot run here, fails it.
# stdin is /dev/null wherever it is not the message: this script may itself be
# arriving on stdin.
resolve_ssh_keygen() {
    local probe rc=1
    command -v ssh-keygen >/dev/null 2>&1 || return 1
    probe="$(mktemp -d)" || return 1
    printf 'x' > "$probe/m"
    if ssh-keygen -q -t ed25519 -N '' -f "$probe/k" </dev/null >/dev/null 2>&1 &&
        ssh-keygen -Y sign -f "$probe/k" -n "$SSH_NAMESPACE" < "$probe/m" > "$probe/s" 2>/dev/null &&
        ssh_allow "$(cut -d' ' -f2 "$probe/k.pub")" > "$probe/allowed" &&
        ssh_verify "$probe/allowed" "$probe/s" "$probe/m"; then
        rc=0
    fi
    rm -rf "$probe"
    return "$rc"
}

# ssh_allow KEY — the allowed-signers line: one key, for one namespace.
ssh_allow() {
    printf 'release namespaces="%s" ssh-ed25519 %s\n' "$SSH_NAMESPACE" "$1"
}

# ssh_verify ALLOWED SIGNATURE MESSAGE
ssh_verify() {
    ssh-keygen -Y verify -f "$1" -I release -n "$SSH_NAMESPACE" -s "$2" < "$3" >/dev/null 2>&1
}

SCRIPT_URL="https://raw.githubusercontent.com/kodflow/ktn/main/install.sh"

# shell_quote VALUE — VALUE as one single-quoted shell word.
shell_quote() {
    printf '%s\n' "$1" | sed -e "s/'/'\\\\''/g" -e "1s/^/'/" -e "\$s/\$/'/"
}

# openssl_remedy — the commands to paste, nothing to fill in. What the user asked
# for is repeated, quoted, so that the second run installs the same thing; the
# values are printed, never evaluated, and with printf, since `echo -e` would
# rewrite their backslashes.
openssl_remedy() {
    local install="" again="" name sudo="sudo "
    [ "$(id -u)" != 0 ] || sudo=""
    if [ "$OS" = "darwin" ]; then
        install="brew install openssl@3"
        again="OPENSSL=\"\$(brew --prefix openssl@3)/bin/openssl\" "
    elif command -v apt-get >/dev/null 2>&1; then
        install="${sudo}apt-get update && ${sudo}apt-get install -y openssl"
    elif command -v dnf >/dev/null 2>&1; then
        install="${sudo}dnf install -y openssl"
    elif command -v apk >/dev/null 2>&1; then
        install="${sudo}apk add openssl"
    fi
    for name in KTN_VERSION KTN_BASE_URL KTN_INSTALL_DIR KTN_REPO KTN_SKIP_MCP_CONFIG; do
        [ -z "${!name:-}" ] || again="${again}${name}=$(shell_quote "${!name}") "
    done
    printf '\nInstall OpenSSL 3, then run the installer again:\n\n'
    [ -z "$install" ] || printf '  %s\n' "$install"
    printf '  curl -fsSL %s | %sbash\n\n' "$SCRIPT_URL" "$again"
    [ "$OS" = "darwin" ] || printf '%s\n%s\n\n' \
        "The openssl package is OpenSSL 3 from Debian 12, Ubuntu 22.04, Fedora 36, RHEL 9 and Alpine 3.17 on." \
        "Elsewhere, install OpenSSL 3 another way and set OPENSSL to its path."
}

# The tool is chosen by what THIS machine can do, never by which signature the
# release offers: removing a file from a release cannot pick a weaker check, as
# both are the same ed25519 key over the same bytes and there is no third way.
if resolve_openssl; then
    VERIFIER="openssl"
elif resolve_ssh_keygen; then
    VERIFIER="ssh-keygen"
    OPENSSL=""
    SIGNATURE_FILE="$SSH_SIGNATURE_FILE"
else
    openssl_remedy >&2
    die "Nothing here can verify an ed25519 signature (needed to check ${SIGNATURE_FILE}): neither an openssl (macOS /usr/bin/openssl is LibreSSL, which cannot) nor ssh-keygen (OpenSSH 8.1 or later)."
fi

# ─────────────────────────────────────────────────────────────
# Installation directory
#
# KTN_INSTALL_DIR names it outright, created when missing, with no PATH advice:
# the agent plugin's first-use step installs into its own data
# directory and calls its binaries by absolute path, so nothing may land in
# /usr/local/bin or ~/.local/bin on its behalf.
# ─────────────────────────────────────────────────────────────
if [ -n "${KTN_INSTALL_DIR:-}" ]; then
    INSTALL_DIR="$KTN_INSTALL_DIR"
    mkdir -p "$INSTALL_DIR" || die "Cannot create ${INSTALL_DIR}"
elif [ -w "/usr/local/bin" ]; then
    INSTALL_DIR="/usr/local/bin"
elif [ -n "${HOME:-}" ]; then
    INSTALL_DIR="$HOME/.local/bin"
    mkdir -p "$INSTALL_DIR"

    # Add to PATH if not already there
    if [[ ":${PATH:-}:" != *":$INSTALL_DIR:"* ]]; then
        echo -e "${YELLOW}💡 Adding $INSTALL_DIR to PATH${NC}"
        echo ""
        echo -e "${YELLOW}Add this to your shell profile (~/.bashrc, ~/.zshrc, etc.):${NC}"
        echo -e "${GREEN}export PATH=\"\$HOME/.local/bin:\$PATH\"${NC}"
        echo ""
    fi
else
    die "Cannot determine installation directory"
fi

# Absolute from here on: BINARY_PATH is written into mcp.json as a command, and
# a relative one (KTN_INSTALL_DIR=./tools) would resolve against whatever
# directory the MCP client happens to start from. Resolved after mkdir, since
# `cd` needs the directory to exist. CDPATH is cleared for that `cd`: with an
# exported CDPATH and a relative name, `cd` prints the directory it chose, and
# the value became that line plus pwd's, two paths in one.
INSTALL_DIR="$(CDPATH='' cd -- "$INSTALL_DIR" && pwd -P)" \
    || die "Cannot resolve installation directory: $INSTALL_DIR"

echo -e "${YELLOW}📂 Installation directory: $INSTALL_DIR${NC}"

# ─────────────────────────────────────────────────────────────
# Version resolution
#
# `releases/latest` is resolved through its HTTP redirect rather than the REST
# API: the API is rate limited to 60 anonymous calls per hour and per IP, which
# a CI runner exhausts quickly.
# ─────────────────────────────────────────────────────────────
if [ -n "$BASE_URL_OVERRIDE" ]; then
    # Refused here with a message rather than by curl's --proto below, which
    # would only say the protocol is disabled.
    case "$BASE_URL_OVERRIDE" in
        https://?*) ;;
        *) die "KTN_BASE_URL must be an https:// address, got: ${BASE_URL_OVERRIDE}" ;;
    esac
    # One trailing slash dropped: the address an operator pastes often has it.
    BASE_URL="${BASE_URL_OVERRIDE%/}"
    echo -e "${GREEN}✅ Release directory: ${BASE_URL} (KTN_BASE_URL)${NC}"
else
    echo -e "${YELLOW}🔍 Fetching release information...${NC}"

    if [ "$VERSION" = "latest" ]; then
        EFFECTIVE_URL=$(curl -fsSL --retry 3 --proto '=https' -o /dev/null \
            -w '%{url_effective}' "https://github.com/${REPO}/releases/latest") \
            || die "Cannot reach https://github.com/${REPO}/releases/latest"
        VERSION="${EFFECTIVE_URL##*/}"
    fi

    case "$VERSION" in
        ""|*/*|latest)
            die "Cannot resolve a release tag for ${REPO}"
            ;;
    esac

    echo -e "${GREEN}✅ Found version: ${VERSION}${NC}"

    BASE_URL="https://github.com/${REPO}/releases/download/${VERSION}"
fi

# ─────────────────────────────────────────────────────────────
# Download
# ─────────────────────────────────────────────────────────────
TEMP_DIR=$(mktemp -d)
# The temp dir holds the archive and the extracted binary; drop it on every
# exit path, including the failures above the install step.
# STAGED_BINARY is created later, inside INSTALL_DIR rather than TEMP_DIR (the
# final step must be a same-filesystem rename). An interrupt between its mktemp
# and the mv would otherwise strand an executable next to the real binary, so
# the trap clears it too. After a successful mv the pathname is already gone,
# which makes the rm a harmless no-op.
STAGED_BINARY=""
trap 'rm -rf "$TEMP_DIR"; [ -n "$STAGED_BINARY" ] && rm -f "$STAGED_BINARY"' EXIT

echo -e "${YELLOW}⬇️  Downloading ${ASSET_NAME}...${NC}"
curl -fsSL --retry 3 --proto '=https' -o "${TEMP_DIR}/${ASSET_NAME}" \
    "${BASE_URL}/${ASSET_NAME}" \
    || die "Download failed: ${BASE_URL}/${ASSET_NAME}"

echo -e "${YELLOW}⬇️  Downloading ${CHECKSUM_FILE}...${NC}"
curl -fsSL --retry 3 --proto '=https' -o "${TEMP_DIR}/${CHECKSUM_FILE}" \
    "${BASE_URL}/${CHECKSUM_FILE}" \
    || die "Download failed: ${BASE_URL}/${CHECKSUM_FILE}"

# Absent is a refusal, not a downgrade to the unsigned check: every release
# publishes it, so a missing one is exactly what a substituted release looks
# like. There is deliberately no option to skip this.
echo -e "${YELLOW}⬇️  Downloading ${SIGNATURE_FILE}...${NC}"
curl -fsSL --retry 3 --proto '=https' -o "${TEMP_DIR}/${SIGNATURE_FILE}" \
    "${BASE_URL}/${SIGNATURE_FILE}" \
    || {
        if [ "$VERIFIER" != "openssl" ]; then
            echo -e "${YELLOW}Releases before v1.55.0, and mirrors that do not copy ${SIGNATURE_FILE}, can only be checked with openssl.${NC}" >&2
            openssl_remedy >&2
        fi
        die "Download failed: ${BASE_URL}/${SIGNATURE_FILE} (a release without a signature is refused)"
    }

# ─────────────────────────────────────────────────────────────
# Signature verification — before a single line of checksums.txt is read.
#
# With ssh-keygen: OpenSSH checks the key, the namespace and the signature.
#
# With openssl: ed25519 over the manifest's raw bytes, published as one line
# of base64. The anchor becomes a PEM by text alone: the DER prefix of an
# ed25519 SubjectPublicKeyInfo is 12 bytes, so its base64 (MCowBQYDK2VwAyEA)
# concatenates with the key's own base64 without re-encoding anything.
# ─────────────────────────────────────────────────────────────
case "$RELEASE_ANCHOR" in
    ""|__*__) die "This installer carries no release anchor, so it cannot verify anything" ;;
esac
if [ "$VERIFIER" = "ssh-keygen" ]; then
    ssh_allow "$RELEASE_ANCHOR_SSH" > "${TEMP_DIR}/allowed-signers"
    ssh_verify "${TEMP_DIR}/allowed-signers" "${TEMP_DIR}/${SIGNATURE_FILE}" "${TEMP_DIR}/${CHECKSUM_FILE}" \
        || die "The signature of ${CHECKSUM_FILE} does not verify against the release anchor: refusing to install"
else
    printf -- '-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEA%s=\n-----END PUBLIC KEY-----\n' \
        "${RELEASE_ANCHOR%=}" > "${TEMP_DIR}/release-anchor.pem"
    "$OPENSSL" base64 -d -A -in "${TEMP_DIR}/${SIGNATURE_FILE}" -out "${TEMP_DIR}/${SIGNATURE_FILE}.bin" 2>/dev/null \
        || die "${SIGNATURE_FILE} is not base64"
    "$OPENSSL" pkeyutl -verify -pubin -inkey "${TEMP_DIR}/release-anchor.pem" -rawin \
        -in "${TEMP_DIR}/${CHECKSUM_FILE}" -sigfile "${TEMP_DIR}/${SIGNATURE_FILE}.bin" >/dev/null 2>&1 \
        || die "The signature of ${CHECKSUM_FILE} does not verify against the release anchor: refusing to install"
fi

echo -e "${GREEN}✅ Signature of ${CHECKSUM_FILE} verified (ed25519, ${VERIFIER})${NC}"

# ─────────────────────────────────────────────────────────────
# Checksum verification — before extraction, never after: extracting an
# unverified archive is what the verification is meant to prevent.
# ─────────────────────────────────────────────────────────────
EXPECTED_SHA=$(awk -v name="$ASSET_NAME" '$2 == name || $2 == "*" name { print $1 }' \
    "${TEMP_DIR}/${CHECKSUM_FILE}" | head -n 1)

if [ -z "$EXPECTED_SHA" ]; then
    die "${ASSET_NAME} has no entry in ${CHECKSUM_FILE}"
fi

if command -v sha256sum >/dev/null 2>&1; then
    ACTUAL_SHA=$(sha256sum "${TEMP_DIR}/${ASSET_NAME}" | awk '{print $1}')
elif command -v shasum >/dev/null 2>&1; then
    ACTUAL_SHA=$(shasum -a 256 "${TEMP_DIR}/${ASSET_NAME}" | awk '{print $1}')
elif [ -z "$OPENSSL" ]; then
    die "No SHA-256 tool found (sha256sum or shasum required)"
else
    # $OPENSSL is the executable resolve_openssl validated with a real round
    # trip: never a second, unchecked lookup on PATH.
    ACTUAL_SHA=$("$OPENSSL" dgst -sha256 "${TEMP_DIR}/${ASSET_NAME}" | awk '{print $NF}') \
        || die "Cannot compute the SHA-256 of ${ASSET_NAME}"
fi

if [ "$EXPECTED_SHA" != "$ACTUAL_SHA" ]; then
    echo -e "${RED}   expected: ${EXPECTED_SHA}${NC}" >&2
    echo -e "${RED}   actual:   ${ACTUAL_SHA}${NC}" >&2
    die "Checksum mismatch for ${ASSET_NAME}"
fi

echo -e "${GREEN}✅ Checksum verified (sha256)${NC}"

# ─────────────────────────────────────────────────────────────
# Extraction
# ─────────────────────────────────────────────────────────────
EXTRACT_DIR="${TEMP_DIR}/extract"
mkdir -p "$EXTRACT_DIR"

case "$ARCHIVE_EXT" in
    tar.gz)
        tar -xzf "${TEMP_DIR}/${ASSET_NAME}" -C "$EXTRACT_DIR" \
            || die "Failed to extract ${ASSET_NAME}"
        ;;
    zip)
        command -v unzip >/dev/null 2>&1 || die "unzip is required to install ${ASSET_NAME}"
        unzip -q -o "${TEMP_DIR}/${ASSET_NAME}" -d "$EXTRACT_DIR" \
            || die "Failed to extract ${ASSET_NAME}"
        ;;
esac

# The archive holds the binary at its root, but tolerate a nested layout so a
# future change to the packaging does not silently break the installer.
EXTRACTED_BINARY="${EXTRACT_DIR}/${BINARY_NAME}"
if [ ! -f "$EXTRACTED_BINARY" ]; then
    EXTRACTED_BINARY=$(find "$EXTRACT_DIR" -type f -name "$BINARY_NAME" | head -n 1)
fi

if [ -z "$EXTRACTED_BINARY" ] || [ ! -f "$EXTRACTED_BINARY" ]; then
    die "${BINARY_NAME} not found inside ${ASSET_NAME}"
fi

# ─────────────────────────────────────────────────────────────
# Install
# ─────────────────────────────────────────────────────────────
chmod +x "$EXTRACTED_BINARY"
# Stage inside INSTALL_DIR so the final step is a same-filesystem rename:
# an interrupted install then leaves the previous binary intact instead of a
# truncated one. Replacing a running binary in place fails on Linux (ETXTBSY),
# and rename() over a busy target does not, which is the other reason to stage.
STAGED_BINARY=$(mktemp "${INSTALL_DIR}/${BINARY_NAME}.XXXXXX") \
    || die "Cannot stage into ${INSTALL_DIR}"
cp "$EXTRACTED_BINARY" "$STAGED_BINARY" \
    || die "Cannot stage into ${INSTALL_DIR}"
chmod 0755 "$STAGED_BINARY"
mv -f "$STAGED_BINARY" "${INSTALL_DIR}/${BINARY_NAME}" \
    || die "Cannot install to ${INSTALL_DIR}"

echo -e "${GREEN}✅ Installed to ${INSTALL_DIR}/${BINARY_NAME}${NC}"

# The thin hook client ships in the same archive, so the checksum
# verified above covers it too. Installed beside ktn-linter, staged and renamed
# the same way; an archive that predates it carries none and installs as before.
HOOK_NAME="ktn-hook"
[ "$BINARY_NAME" = "ktn-linter.exe" ] && HOOK_NAME="ktn-hook.exe"
EXTRACTED_HOOK="${EXTRACT_DIR}/${HOOK_NAME}"
if [ -f "$EXTRACTED_HOOK" ]; then
    STAGED_HOOK=$(mktemp "${INSTALL_DIR}/${HOOK_NAME}.XXXXXX") \
        || die "Cannot stage into ${INSTALL_DIR}"
    cp "$EXTRACTED_HOOK" "$STAGED_HOOK" \
        || die "Cannot stage into ${INSTALL_DIR}"
    chmod 0755 "$STAGED_HOOK"
    mv -f "$STAGED_HOOK" "${INSTALL_DIR}/${HOOK_NAME}" \
        || die "Cannot install to ${INSTALL_DIR}"
    echo -e "${GREEN}✅ Installed to ${INSTALL_DIR}/${HOOK_NAME}${NC}"
fi

# Verify the binary we just wrote, never whatever `command -v` resolves: an
# older ktn-linter earlier in PATH would otherwise report a success that says
# nothing about this install.
BINARY_PATH="${INSTALL_DIR}/${BINARY_NAME}"
VERSION_OUTPUT=$("$BINARY_PATH" version 2>&1) || die "Installed binary is not runnable"
echo -e "${GREEN}✅ Installation verified: ${VERSION_OUTPUT}${NC}"

# KTN_SKIP_MCP_CONFIG=1 stops here: the caller wires the server itself (the
# agent plugin declares it in its plugin.json), so neither the PATH advice nor the
# edit of a .mcp.json in the current directory below applies to it.
if [ "${KTN_SKIP_MCP_CONFIG:-}" = "1" ]; then
    exit 0
fi

if ! command -v "$BINARY_NAME" >/dev/null 2>&1; then
    echo -e "${YELLOW}⚠️  Binary installed but not in PATH${NC}"
    echo -e "${YELLOW}   Run: export PATH=\"$INSTALL_DIR:\$PATH\"${NC}"
fi

# ─────────────────────────────────────────────────────────────
# MCP Configuration (Auto-inject ktn-linter into .mcp.json)
# Supports both "mcpServers" and "servers" top-level keys.
# ─────────────────────────────────────────────────────────────
configure_mcp() {
    local mcp_file="$1"
    local binary="$2"

    [ -f "$mcp_file" ] || return 1

    if ! command -v jq &> /dev/null; then
        echo -e "${YELLOW}⚠️  jq not found, skipping MCP configuration for $mcp_file${NC}"
        return 1
    fi

    if ! jq empty "$mcp_file" 2>/dev/null; then
        echo -e "${YELLOW}⚠️  $mcp_file is not valid JSON, skipping${NC}"
        return 1
    fi

    # Detect which top-level key the file uses
    local server_key=""
    if jq -e '.mcpServers' "$mcp_file" >/dev/null 2>&1; then
        server_key="mcpServers"
    elif jq -e '.servers' "$mcp_file" >/dev/null 2>&1; then
        server_key="servers"
    else
        # No server key exists yet — use mcpServers as default
        server_key="mcpServers"
    fi

    # Skip if ktn-linter is already configured
    if jq -e --arg k "$server_key" '.[$k]["ktn-linter"]' "$mcp_file" >/dev/null 2>&1; then
        echo -e "${GREEN}✅ ktn-linter already in $mcp_file ($server_key)${NC}"
        return 0
    fi

    # Build the ktn-linter MCP server entry
    local ktn_config
    ktn_config=$(jq -n --arg cmd "$binary" '{
        command: $cmd,
        args: ["mcp", "serve"],
        env: {}
    }')

    # Inject into the file
    local tmp_file
    tmp_file=$(mktemp "${mcp_file}.tmp.XXXXXX") || return 1

    if jq --arg k "$server_key" --argjson cfg "$ktn_config" \
       '(.[$k] // {}) as $s | .[$k] = ($s + {"ktn-linter": $cfg})' \
       "$mcp_file" > "$tmp_file" && jq empty "$tmp_file" 2>/dev/null; then
        # Checked by hand: this function runs as an `if` condition in the
        # caller, where set -e is off, so a failed mv would fall through to the
        # success line below.
        if ! mv "$tmp_file" "$mcp_file"; then
            rm -f "$tmp_file"
            echo -e "${RED}❌ Failed to replace $mcp_file${NC}"
            return 1
        fi
        echo -e "${GREEN}✅ ktn-linter added to $mcp_file ($server_key)${NC}"
    else
        rm -f "$tmp_file"
        echo -e "${RED}❌ Failed to inject ktn-linter into $mcp_file${NC}"
        return 1
    fi
}

echo ""
echo -e "${BLUE}═══════════════════════════════════════${NC}"
echo -e "${BLUE}  MCP Configuration (Auto-detect)     ${NC}"
echo -e "${BLUE}═══════════════════════════════════════${NC}"
echo ""

MCP_CONFIGURED=false
for candidate in "./.mcp.json" "./.vscode/mcp.json"; do
    if [ -f "$candidate" ]; then
        if configure_mcp "$candidate" "$BINARY_PATH"; then
            MCP_CONFIGURED=true
        fi
    fi
done

if [ "$MCP_CONFIGURED" = false ]; then
    echo -e "${YELLOW}💡 No .mcp.json found in current directory${NC}"
    echo -e "${YELLOW}   To add ktn-linter as an MCP server, add this to your .mcp.json:${NC}"
    echo ""
    echo -e "${GREEN}  {${NC}"
    echo -e "${GREEN}    \"mcpServers\": {${NC}"
    echo -e "${GREEN}      \"ktn-linter\": {${NC}"
    echo -e "${GREEN}        \"command\": \"$BINARY_PATH\",${NC}"
    echo -e "${GREEN}        \"args\": [\"mcp\", \"serve\"],${NC}"
    echo -e "${GREEN}        \"env\": {}${NC}"
    echo -e "${GREEN}      }${NC}"
    echo -e "${GREEN}    }${NC}"
    echo -e "${GREEN}  }${NC}"
    echo ""
fi

echo ""
echo -e "${BLUE}╔════════════════════════════════════════╗${NC}"
echo -e "${BLUE}║   Installation Complete! 🎉           ║${NC}"
echo -e "${BLUE}╚════════════════════════════════════════╝${NC}"
echo ""
echo -e "${GREEN}Usage:${NC}"
echo -e "  ${YELLOW}ktn-linter run ./...${NC}            # Lint your project"
echo -e "  ${YELLOW}ktn-linter run --help${NC}           # Show help"
echo -e "  ${YELLOW}make lint${NC}                       # If Makefile configured"
echo ""
echo -e "${GREEN}Documentation:${NC}"
echo -e "  ${BLUE}https://github.com/${REPO}${NC}"
echo ""
