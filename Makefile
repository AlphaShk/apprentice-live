# Apprentice -- common commands. `make help` lists them.
.PHONY: help setup build test serve guest-pair guest-update research mcp-check selftest deploy restart tunnel share-line clean

help:
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-14s %s\n", $$1, $$2}'

setup: ## install Python dependencies (needs uv)
	uv sync

build: ## compile the Windows-side programs (needs the dotnet SDK; works on macOS)
	uv run apprentice build

test: ## run the test suite (no VM needed)
	uv run pytest -q

serve: ## start the host service and web page on http://127.0.0.1:8765
	uv run apprentice serve

guest-pair: ## first time: print the line to paste into PowerShell in Windows
	uv run apprentice guest pair

guest-update: ## after changing guest/: send the files to the running worker and restart it
	uv run apprentice guest update

research: ## researcher: 15 experiments on book_invoice in the VM, keeps what the app answers
	uv run apprentice lab research book_invoice

mcp-check: ## connector: list the MCP tools the way an agent sees them (service must be running)
	uv run apprentice mcp --list

selftest: ## real VM, 6 min: scripted people teach, replay, bulk, review. Clears the record list and the demo app's data
	uv run apprentice selftest

deploy: ## VM laptop only: refuse if the screen is busy, pull, test, restart, check (ISSUE=<n> comments the result)
	ISSUE="$(ISSUE)" CHECK="$(CHECK)" scripts/deploy.sh

restart: ## VM laptop: restart the background service make deploy started (after a change to .env); refuses if the screen is busy
	scripts/deploy.sh --restart

SHARE_HOST ?=
SHARE_PORT ?= 8766
tunnel: ## teammate: forward the VM laptop's service to http://127.0.0.1:8766 (SHARE_HOST=<its Tailscale name>)
	@test -n "$(SHARE_HOST)" || { echo "Give the VM laptop's Tailscale name: make tunnel SHARE_HOST=<name>  (the owner's make share-line prints it)"; exit 1; }
	@echo "Forwarding http://127.0.0.1:$(SHARE_PORT) to the service on $(SHARE_HOST). Ctrl+C ends it."
	@echo "In another terminal: export APPRENTICE_PORT=$(SHARE_PORT), then uv run apprentice guest status"
	ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o StrictHostKeyChecking=accept-new -L $(SHARE_PORT):127.0.0.1:8765 apprentice-share@$(SHARE_HOST)

share-line: ## VM laptop: print the line a teammate runs to reach this service
	@name=$$( (tailscale status --json 2>/dev/null || /Applications/Tailscale.app/Contents/MacOS/Tailscale status --json 2>/dev/null) | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null ); \
	if [ -z "$$name" ]; then echo "Tailscale is not running on this Mac; install it and sign in first (README, Working as a team)."; exit 1; fi; \
	echo "Teammate, in your clone:  make tunnel SHARE_HOST=$$name"; \
	echo "then open http://127.0.0.1:$(SHARE_PORT) and use APPRENTICE_PORT=$(SHARE_PORT) for apprentice commands."

clean: ## remove local state (job list, screenshots); keeps taught skills
	rm -rf var/blobs var/apprentice.sqlite*
