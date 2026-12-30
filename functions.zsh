# Remove the old alias when reloading an existing shell.
unalias c 2>/dev/null

# Copy a file, command output (including errors), or stdin to the clipboard.
function c() {
    # A single existing file takes precedence over a command of the same name.
    if (( $# > 0 )) && ! { (( $# == 1 )) && [[ -f "$1" ]]; }; then
        local -a copy_status
        "$@" 2>&1 | c
        copy_status=("${pipestatus[@]}")
        # Report clipboard failures first; otherwise preserve the command status.
        if (( copy_status[2] != 0 )); then
            return "${copy_status[2]}"
        fi
        return "${copy_status[1]}"
    fi

    # SSH has no local display; ask the client terminal to set its clipboard.
    if [[ -n "$SSH_TTY" || -n "$SSH_CONNECTION" || -n "$SSH_CLIENT" ]]; then
        if ! (( $+commands[base64] )); then
            print -u2 'c: base64 is required for clipboard copying over SSH.'
            return 1
        fi
        local encoded
        if (( $# == 1 )); then
            encoded=$(base64 < "$1") || return
        else
            encoded=$(base64) || return
        fi
        encoded=${encoded//$'\n'/}
        encoded=${encoded//$'\r'/}
        if [[ -n "$TMUX" ]]; then
            printf '\033Ptmux;\033\033]52;c;%s\a\033\\' "$encoded" > /dev/tty
        else
            printf '\033]52;c;%s\a' "$encoded" > /dev/tty
        fi || return $?
        printf '%s\n' "📋 Sent ${1:-stdin} to terminal clipboard (OSC 52)" | box >&2
        return 0
    fi

    local -a clipboard
    if [[ "$OSTYPE" == darwin* ]] && (( $+commands[pbcopy] )); then
        clipboard=(pbcopy)
    elif [[ -n "$WAYLAND_DISPLAY" ]] && (( $+commands[wl-copy] )); then
        clipboard=(wl-copy)
    elif [[ -n "$DISPLAY" ]] && (( $+commands[xclip] )); then
        clipboard=(xclip -selection clipboard)
    elif [[ -n "$DISPLAY" ]] && (( $+commands[xsel] )); then
        clipboard=(xsel --clipboard --input)
    else
        print -u2 'c: no clipboard tool available; use pbcopy on macOS, wl-copy on Wayland, or xclip/xsel on X11 (requires a graphical session).'
        return 1
    fi

    if (( $# == 1 )); then
        "${clipboard[@]}" < "$1"
    else
        "${clipboard[@]}"
    fi || return $?
    printf '%s\n' "📋 Copied ${1:-stdin} to clipboard" | box >&2
}

function delb() {
    # support multiline paste: collect all args or stdin
    if [[ ! -t 0 ]]; then
        python3 "$DOTFILES_DIR/dotfiles/scripts/del_branches.py" "$@"
    else
        python3 "$DOTFILES_DIR/dotfiles/scripts/del_branches.py" "$@"
    fi
}


function dot() {
    local quiet=false
    if [[ "$1" == "-q" || "$1" == "--quiet" ]]; then
        quiet=true
        shift
    fi
  local dotfiles="$DOTFILES_DIR/dotfiles"
  local dirty=$(git -C "$dotfiles" status --porcelain)

  [[ "$quiet" == true ]] || box start "🔄 pulling... "
  [[ "$quiet" == true ]] || box line ""

  if [[ -n "$dirty" ]]; then
      git -C "$dotfiles" stash -u &>/dev/null
      git -C "$dotfiles" pull &>/dev/null
      git -C "$dotfiles" stash pop &>/dev/null
  else
      git -C "$dotfiles" pull &>/dev/null
  fi

  source ~/.zshrc
  [[ "$quiet" == true ]] || box end "✅ reloaded"
}

function last() {
    local cmd=$(history | grep "$*" | grep -v "last $*" | tail -1 | sed 's/^ *[0-9]* *//')
    if [[ -z "$cmd" ]]; then
        box "No history found for: $*"
        return 1
    fi
    box "⏮  $cmd"
    eval "$cmd"
}

function box() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/boxprint.py" "$@"
}

function ignore() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/gitignore_local.py" "$@"
}

function uncommit {
  python3 "$DOTFILES_DIR/dotfiles/scripts/uncommit.py" "$@"
}

function stale {
  python3 "$DOTFILES_DIR/dotfiles/scripts/stale_branches.py" "$@"
}

# Time any command
function t() {
    local start=$EPOCHREALTIME
    eval "$@"
    local elapsed=$(( EPOCHREALTIME - start ))
    printf "\n⏱  Finished in %.2fs\n" $elapsed
}

function dev {
  if (( $+commands[devin-desktop] )); then
    devin-desktop "$@"
  else
    echo "devin-desktop not found" >&2
    return 1
  fi
}

function dbc() {
  python3 "$DOTFILES_DIR/dotfiles/scripts/db_connect.py" "$@"
}

# grep with default options
function s {
  if [[ $# -eq 0 ]]; then
    echo "Usage: s <pattern> [file...]"
    echo "       ... | s <pattern>"
    return 1
  elif [[ -t 0 ]]; then
    # No stdin input, use recursive grep
    grep -r -n -i --color=auto "$@"
  else
    # Has stdin input, use regular grep
    grep -n -i --color=auto "$@"
  fi
}

# get a particular line from output
function line {
  local lineno=$1
  sed -n "${lineno}p"
}

# find files
function ff {
  local search_dir="${1:-.}"
  local filename="${2:-*}"
  local depth="${3}"

  if [[ -z "$depth" ]]; then
    find "$search_dir" -type f -name "${filename}*"
  else
    find "$search_dir" -type f -maxdepth "$depth" -name "${filename}*"
  fi
}

# git log
function gl {
  if [[ $# -eq 0 ]]; then
    git --no-pager log -1
  else
    git --no-pager log -"$1"
  fi
}

function lab() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/lab.py" "$@"
}

function sym() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/sym.py" "$@"
}

function reb-edit() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/rebase_edit.py" "$@"
}

function capture() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/capture.py" "$@"
}

function fixup() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/fixup.py" "$@"
}

function blame() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/blame.py" "$@"
}

function help() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/help.py" "$@"
}

function gif() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/gif.py" "$@"
}

function convert() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/convert.py" "$@"
}

function kp() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/kill_port.py" "$@"
}

function patch() {
    python3 "$DOTFILES_DIR/dotfiles/scripts/git/git_patch.py" "$@"
}

# Show total disk usage for one or more files or directories.
function size() {
    du -sh "$@"
}

<<<<<<< Updated upstream
yaml() { python3 "$DOTFILES_DIR/dotfiles/scripts/yaml.py" "$@"; }
=======
# Count files and directories in a directory (default: current, one level, incl. hidden). Use -r to recurse.
function count() {
    local recursive=false
    if [[ "$1" == "-r" || "$1" == "--recursive" ]]; then
        recursive=true
        shift
    fi
    local dir="${1:-.}"
    if [[ ! -d "$dir" ]]; then
        echo "count: not a directory: $dir" >&2
        return 1
    fi
    local depth=(-maxdepth 1)
    [[ "$recursive" == true ]] && depth=()
    local files=$(find "$dir" -mindepth 1 "${depth[@]}" -type f | wc -l | tr -d ' ')
    local dirs=$(find "$dir" -mindepth 1 "${depth[@]}" -type d | wc -l | tr -d ' ')
    echo "files: $files"
    echo "dirs:  $dirs"
}
>>>>>>> Stashed changes
