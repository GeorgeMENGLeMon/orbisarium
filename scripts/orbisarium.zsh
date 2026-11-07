# Source this file from ~/.zshrc. It does not start anything until invoked.
orbi-proto() {
  local repo="${ORBISARIUM_REPO:-$HOME/Project/GetInformation/my-information-research-lab}"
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
  local repo="${ORBISARIUM_REPO:-$HOME/Project/GetInformation/my-information-research-lab}"
  if [[ ! -f "$repo/scripts/local_workpad.py" ]]; then
    print -u2 -- "Orbisarium checkout not found: $repo. Set ORBISARIUM_REPO."
    return 1
  fi
  command "${ORBISARIUM_PYTHON:-python3}" "$repo/scripts/local_workpad.py" "$@"
}
