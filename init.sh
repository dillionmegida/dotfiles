#!/bin/sh
set -eu

repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
target="$repo_dir/.zshrc"
link="$HOME/.zshrc"

if [ -L "$link" ]; then
    printf '%s\n' '~/.zshrc is already linked.'
    exit 0
fi

if [ -e "$link" ]; then
    printf '%s' '~/.zshrc already exists. Delete it and create a symlink? [y/N] '
    answer=
    read -r answer || answer=
    case "$answer" in
        y|Y|yes|YES) rm -- "$link" ;;
        *) printf '%s\n' 'Cancelled.'; exit 0 ;;
    esac
fi

ln -s "$target" "$link"
printf '%s\n' 'Linked ~/.zshrc. Run: source ~/.zshrc'
