# Source this file from ~/.zshrc. It does not start anything until invoked.
typeset -g _orbi_script_repo="${${(%):-%x}:A:h:h}"
orbi-proto() {
  local repo="${ORBISARIUM_REPO:-$_orbi_script_repo}"
  local script="local_workpad.py" argument
  local -a forwarded=()
  for argument in "$@"; do
    case "$argument" in
      --demo) script="preview_prototype.py" ;;
      --original|--directory|--directory=*)
        script="preview_prototype.py"
        forwarded+=("$argument") ;;
      *) forwarded+=("$argument") ;;
    esac
  done
  if [[ ! -f "$repo/scripts/$script" ]]; then
    print -u2 -- "Orbisarium checkout not found: $repo. Set ORBISARIUM_REPO to its location."
    return 1
  fi
  command "${ORBISARIUM_PYTHON:-python3}" "$repo/scripts/$script" "${forwarded[@]}"
}

# Real local reading and private research notes. No model or collection worker.
orbi-workpad() {
  local repo="${ORBISARIUM_REPO:-$_orbi_script_repo}"
  if [[ ! -f "$repo/scripts/local_workpad.py" ]]; then
    print -u2 -- "Orbisarium checkout not found: $repo. Set ORBISARIUM_REPO."
    return 1
  fi
  command "${ORBISARIUM_PYTHON:-python3}" "$repo/scripts/local_workpad.py" "$@"
}
