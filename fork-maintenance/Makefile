SHELL := /bin/bash
.SHELLFLAGS := -euo pipefail -c
.DEFAULT_GOAL := help
.NOTPARALLEL:

override PYTHON := python3
AUTOMATION_ROOT := $(abspath $(CURDIR))
REPOSITORY_ROOT := $(abspath $(AUTOMATION_ROOT)/..)
CONTRIB := $(PYTHON) $(AUTOMATION_ROOT)/tools/contrib.py
DEV_ENVIRONMENT := $(PYTHON) $(AUTOMATION_ROOT)/tools/dev_environment.py
DEV_VENV := $(REPOSITORY_ROOT)/.artifacts/fork-maintenance/dev-venv
LIVE_PYTHON := $(DEV_VENV)/bin/python
LIVE_JOB := $(LIVE_PYTHON) $(AUTOMATION_ROOT)/infra/live/job.py
LIVE_SUITE := $(LIVE_PYTHON) $(AUTOMATION_ROOT)/infra/live/suite.py
LIVE_LOG_AUDIT := $(LIVE_PYTHON) $(AUTOMATION_ROOT)/infra/live/log_audit.py
LIVE_CONFIG := $(PYTHON) $(AUTOMATION_ROOT)/infra/live/live_config.py
UPSTREAM_TESTS := $(AUTOMATION_ROOT)/infra/upstream-tests
STANDALONE := $(AUTOMATION_ROOT)/infra/standalone
STANDALONE_JOB := $(PYTHON) $(STANDALONE)/job.py
RUFF := $(DEV_VENV)/bin/ruff

CASE ?=
STACK ?= $(if $(strip $(CASE)),,develop)
RUN ?=
IMAGE_RUN ?=
CYCLE ?=
CONFIRM ?=
SESSION ?=
TARGET ?= focused
PATCH_MODE ?= patched
IMAGE_TAG_SUFFIX ?=
ENCODING ?= rgb
H264_CLIENT_POLICY ?= strict
ALPHA_SCENARIOS ?= default
APPLICATION ?= zed
LIFECYCLE ?= application-exit
NETWORK_PROFILE ?= $(shell $(LIVE_CONFIG) default-profile)
RENDER_NODE ?=
ZED_DIRECTORY ?=
FROM ?=
GATE ?=
STANDALONE_SERVER_RUN ?=
STANDALONE_CLIENT_RUN ?=
DISTRO ?=
BUILD ?=
ONLY ?=
CPUS ?=
JOBS ?=
THROTTLE ?=
SCRATCH ?=

SELECTOR = $(if $(strip $(CASE)),cases/$(strip $(CASE)),$(if $(strip $(STACK)),stacks/$(strip $(STACK))))
export XPRA_FORK_CASE := $(CASE)
export XPRA_FORK_STACK := $(STACK)
export XPRA_FORK_RUN := $(RUN)
export XPRA_FORK_IMAGE_RUN := $(IMAGE_RUN)
export XPRA_FORK_TARGET := $(TARGET)
export XPRA_FORK_PATCH_MODE := $(PATCH_MODE)
export XPRA_FORK_ENCODING := $(ENCODING)
export XPRA_FORK_H264_CLIENT_POLICY := $(H264_CLIENT_POLICY)
export XPRA_FORK_ALPHA_SCENARIOS := $(ALPHA_SCENARIOS)
export XPRA_FORK_APPLICATION := $(APPLICATION)
export XPRA_FORK_LIFECYCLE := $(LIFECYCLE)
export XPRA_FORK_NETWORK_PROFILE := $(NETWORK_PROFILE)
export XPRA_FORK_RENDER_NODE := $(RENDER_NODE)
export XPRA_FORK_ZED_DIRECTORY := $(ZED_DIRECTORY)
export XPRA_FORK_LIVE_FROM := $(FROM)
export XPRA_FORK_LIVE_GATE := $(GATE)
export XPRA_FORK_STANDALONE_SERVER_RUN := $(STANDALONE_SERVER_RUN)
export XPRA_FORK_STANDALONE_CLIENT_RUN := $(STANDALONE_CLIENT_RUN)
export XPRA_FORK_SELECTOR := $(SELECTOR)
export XPRA_FORK_BUILD := $(BUILD)
export XPRA_FORK_ONLY := $(ONLY)
export XPRA_FORK_CPUS := $(CPUS)
export XPRA_FORK_LIVE_JOBS := $(JOBS)
export XPRA_FORK_THROTTLE := $(THROTTLE)
export XPRA_FORK_DISTRO := $(DISTRO)
export XPRA_ARTIFACT_CONFIRM := $(CONFIRM)
export XPRA_KNOWLEDGE_SESSION := $(SESSION)
# A partial clone must never lazily fetch from its (credentialed) promisor
# remote: missing objects fail closed; `objects-backfill` completes them.
export GIT_NO_LAZY_FETCH := 1

AUTOMATION_PYTHON := $(shell find tools infra cases -type f -name '*.py' -print 2>/dev/null | sort)
AUTOMATION_SHELL := infra/live/start_hardware_fixture.sh infra/live/start_wayland_clipboard_fixture.sh \
	infra/live/start_wayland_keyboard_fixture.sh \
	infra/live/start_wayland_subsurface_fixture.sh \
	infra/live/start_zed.sh \
	infra/standalone/dependencies.sh infra/standalone/fetch.sh infra/standalone/libraries.sh bin/xpra tools/retry.sh \
	infra/upstream-tests/entrypoint.sh

# the parts of `check`:
CHECKS := check-static check-contrib check-tools check-standalone check-live check-upstream-runner lint

# every live test has a second direction, with the server on Debian 13:
LIVE_TARGETS := live-rgb live-h264 live-xpra-detach live-xpra-transport-loss live-xpra-hardware \
	live-xpra-opengl-hardware live-wayland-keyboard live-x11-clipboard live-wayland-subsurface live-wayland-programs \
	live-wayland-programs-opengl
LIVE_EXCHANGED_TARGETS := $(patsubst live-%,live-debian-server-%,$(LIVE_TARGETS))

.PHONY: help check $(CHECKS) typecheck contributor-tests clean artifact-boundary doctor \
	dev-venv dev-venv-check dev-venv-upgrade list repo-status repo-sync master-update develop-rebase objects-backfill \
	patch-start-check isolated-start-check develop-check land-check ci-layout-check ci-prepare ci-master-sync ci-upstream-tests ci-standalone-test ci-standalone-throttled ci-standalone-build ci-live-test ci-standalone-assemble \
	ci-standalone-release ci-downloads-finish ci-downloads-clean \
	case-list case-new case-show case-commit case-check case-promotable case-drop case-review-result develop-squash stack-check \
	case-name-check stack-name-check selector-check optional-selector-check \
	cycle-name-check cycle-clean-plan cycle-clean \
	artifacts-clean-plan artifacts-clean artifacts-check artifact-tests \
	workspace-list workspace-clean workspace-orphans \
	knowledge-new knowledge-index knowledge-check artifacts-close-plan artifacts-close artifacts-close-check \
	run-name-check image-run-name-check test-target-check live-options-check \
	test-image test-image-start test-image-status test-image-logs test-image-wait \
	test-image-collect test-image-remove test-image-abort test-image-cache-remove test-versions \
	test-start test-status test-logs test-wait test-collect test-remove test-abort \
	test-patch-check test-focused test-focused-cython test-focused-no-compat \
	test-quarantine test-quarantine-cython \
	test-quarantine-no-compat test-wayland test-libyuv \
	test-full test-full-cython test-full-no-compat \
	live-all live-without-gpu live-suite-check live-log-audit live-profile-list live-start live-status live-logs live-wait live-collect live-remove live-abort \
	$(LIVE_TARGETS) $(LIVE_EXCHANGED_TARGETS) live-stack-policy-check \
	standalone-start standalone-check standalone-compare standalone-status standalone-logs standalone-wait \
	standalone-collect standalone-remove standalone-abort standalone-local standalone-lock \
	standalone-lock-upgrade standalone-outdated standalone-build-check standalone-document

help:
	@printf '%s\n' \
		'make -C fork-maintenance check' \
		'    Offline static and unit checks for the in-repository automation' \
		'make -C fork-maintenance check-{static,contrib,tools,standalone,live,upstream-runner}' \
		'    One part of them; the parts can run at the same time' \
		'make -C fork-maintenance dev-venv dev-venv-upgrade' \
		'    The one virtual environment for development, from infra/dev/uv.lock; Xpra never runs from it' \
		'make -C fork-maintenance repo-sync' \
		'    Separate operator Git request: fetch and verify equal fork/canonical master refs' \
		'make -C fork-maintenance master-update' \
		'    Separate operator Git request: fast-forward local master to fetched origin/master' \
		'make -C fork-maintenance develop-rebase' \
		'    Explicit upstream refresh: backfill objects, rebase clean develop unsigned onto local master' \
		'make -C fork-maintenance objects-backfill' \
		'    Complete partial-clone objects of local master and HEAD from public upstream HTTPS' \
		'make -C fork-maintenance patch-start-check' \
		'    Verify that the current branch is completely rebased onto local master' \
		'make -C fork-maintenance isolated-start-check' \
		'    Locate the upstream base embedded in the current branch; product paths must be committed' \
		'make -C fork-maintenance case-list' \
		'make -C fork-maintenance case-show CASE=name' \
		'make -s -C fork-maintenance case-commit CASE=name' \
		'    Every case with its Fork-Case commit; show one; print only its SHA' \
		'make -C fork-maintenance case-new CASE=short-behavior-name' \
		'    Create a case directory (schema-3 manifest template, README skeleton)' \
		'make -C fork-maintenance case-review-result CASE=name LIST=file TEXT=file' \
		'    Put the result of a review into the block of its case; several agents may write at once' \
		'make -C fork-maintenance develop-squash' \
		'    Fold pending fixup!/amend!/squash! commits into their case commits' \
		'make -C fork-maintenance case-drop CASE=name' \
		'    Remove one case commit from the history of the current branch (retire it)' \
		'make -C fork-maintenance cycle-clean-plan CYCLE=cycle-name' \
		'make -C fork-maintenance cycle-clean CYCLE=cycle-name CONFIRM=printed-sha256' \
		'    Review, then remove exact finalized cycle results' \
		'make -C fork-maintenance artifacts-clean-plan' \
		'make -C fork-maintenance artifacts-clean CONFIRM=printed-sha256' \
		'make -C fork-maintenance artifacts-check' \
		'    Mid-session housekeeping; keep session work, caches, runtime and unfinished work' \
		'make -C fork-maintenance workspace-list' \
		'make -C fork-maintenance workspace-clean' \
		'    The containers, networks and images of this checkout; remove those which no job owns' \
		'make -C fork-maintenance workspace-orphans' \
		'    Main checkout only: remove the objects of worktrees which do not exist any more' \
		'make -C fork-maintenance knowledge-new SESSION=session-id' \
		'make -C fork-maintenance knowledge-{index,check}' \
		'    Start a distilled session record; regenerate or validate the session registry' \
		'make -C fork-maintenance artifacts-close-plan' \
		'make -C fork-maintenance artifacts-close CONFIRM=printed-sha256' \
		'make -C fork-maintenance artifacts-close-check' \
		'    End a session: discard everything below .artifacts except the knowledge base' \
		'make -C fork-maintenance develop-check' \
		'    Verify every case-commit invariant, each case, the whole stack and the ignore boundary' \
		'make -C fork-maintenance land-check' \
		'    Verify that develop can be fast-forwarded to the current branch' \
		'make -C fork-maintenance ci-layout-check' \
		'    Verify byte-identical disabled upstream workflows and all thin fork workflows' \
		'make -C fork-maintenance ci-master-sync' \
		'    Hosted-only non-forced fast-forward of fork master from upstream master' \
		'make -C fork-maintenance ci-upstream-tests' \
		'    With XPRA_CI_TARGET=full|full-cython|full-no-compat, apply stacks/develop' \
		'    and run that one Ubuntu 26.04 unit-test leg' \
		'make -C fork-maintenance ci-standalone-build' \
		'    Hosted manual workflow: only build the executable of XPRA_CI_DISTRO on XPRA_CI_ARCHITECTURE' \
		'make -C fork-maintenance ci-standalone-{test,throttled}' \
		'    Hosted CI: build it twice and run every scenario; run them again with little of a processor for each container' \
		'make -C fork-maintenance ci-live-test' \
		'    Hosted CI: the live test XPRA_CI_LIVE_GATE, without a GPU, with both builds for XPRA_CI_ARCHITECTURE' \
		'make -C fork-maintenance ci-standalone-assemble' \
		'    Hosted manual workflow: make the files of a release of the executables of all its build jobs, without publishing them' \
		'make -C fork-maintenance ci-standalone-release' \
		'    Hosted manual workflow: publish the executables of all its build jobs' \
		'make -C fork-maintenance case-check CASE=name' \
		'    One case commit applies alone on the base and can be removed from the branch' \
		'make -C fork-maintenance case-promotable CASE=name' \
		'    Fail with the reason when the case must not be offered upstream' \
		'make -C fork-maintenance stack-check STACK=develop' \
		'    Every case commit resolves in order and base + cases reproduces HEAD' \
		'make -C fork-maintenance test-start STACK=develop TARGET=focused RUN=unique-name' \
		'    focused, focused-cython and focused-no-compat build Xpra and run selected modules' \
		'make -C fork-maintenance test-wait RUN=unique-name' \
		'    Run a durable embedded-source container test job' \
		'make -C fork-maintenance test-abort RUN=unique-name' \
		'    Discard only that owned uncollected running/lost or stale completed test job' \
		'make -C fork-maintenance test-image-abort IMAGE_RUN=unique-name' \
		'    Discard an owned uncollected running/lost or stale completed image build' \
		'    IMAGE_TAG_SUFFIX isolates smoke builds' \
		'make -C fork-maintenance live-h264 STACK=develop RUN=unique-name' \
		'make -C fork-maintenance live-profile-list' \
		'    List tracked client network profiles; profiles.yml supplies the default' \
		'make -C fork-maintenance live-xpra-opengl-hardware STACK=develop RUN=unique-name' \
		'make -C fork-maintenance live-all STACK=develop RUN=unique-prefix [JOBS=1]' \
		'    Four of its tests run at the same time; JOBS changes that' \
		'make -C fork-maintenance live-all STACK=develop RUN=unique-prefix FROM=live-h264' \
		'    After a fix, continue with the failed gate and the ones after it (never acceptance)' \
		'make -C fork-maintenance live-without-gpu STACK=develop RUN=unique-prefix [GATE=live-rgb]' \
		'    The profiles which need no GPU, on this computer without its GPU, or one of them (never acceptance)' \
		'    CPUS=4, also for every other live target, gives it four processors which no other such job has' \
		'make -C fork-maintenance live-suite-check STACK=develop RUN=unique-prefix' \
		'    Every patch validation requires all profiles in both directions with all patches on both endpoints' \
		'make -C fork-maintenance live-log-audit RUN=unique-name' \
		'    List the errors and warnings of one collected live run which nothing explains' \
		'make -C fork-maintenance typecheck' \
		'    Strict mypy for explicitly scoped downstream files, not the upstream project' \
		'make -C fork-maintenance live-x11-clipboard STACK=develop RUN=unique-name' \
		'make -C fork-maintenance live-wayland-subsurface STACK=develop RUN=unique-name' \
		'make -C fork-maintenance live-wayland-programs STACK=develop RUN=unique-name' \
		'make -C fork-maintenance live-wayland-programs-opengl STACK=develop RUN=unique-name' \
		'    Several windows, a menu and transparency with the client painting on the GPU' \
		'make -C fork-maintenance live-debian-server-wayland-programs STACK=develop RUN=unique-name' \
		'    live-X has the server on Ubuntu 26.04 and the client on Debian 13, live-debian-server-X the other way round' \
		'make -C fork-maintenance live-wait RUN=unique-name' \
		'make -C fork-maintenance live-abort RUN=unique-name' \
		'    Run or abort a durable physical-GPU profile; outputs stay below .artifacts/' \
		'make -C fork-maintenance standalone-local [DISTRO=ubuntu-26.04]' \
		'    Build HEAD as one executable for this computer; fork-maintenance/bin/xpra starts it' \
		'make -C fork-maintenance standalone-start DISTRO=ubuntu-26.04 RUN=unique-name [SCRATCH=1]' \
		'make -C fork-maintenance standalone-check BUILD=build-name RUN=unique-name [ONLY=ssh,quic] [THROTTLE=0.5]' \
		'make -C fork-maintenance standalone-check BUILD=build-name RUN=unique-name CASE=case-name [PATCH_MODE=tests-only]' \
		'make -C fork-maintenance standalone-{status,logs,wait,collect,remove,abort} RUN=unique-name' \
		'    Build one executable, or run its checks on clean systems, as an owned background job' \
		'make -C fork-maintenance standalone-compare BUILD=build-name RUN=other-build' \
		'    Two builds of the same inputs, one with SCRATCH=1, must have the same bytes' \
		'make -C fork-maintenance standalone-outdated' \
		'    Name what is older than its newest release and what has known vulnerabilities (uses the network)' \
		'make -C fork-maintenance standalone-lock standalone-lock-upgrade' \
		'    Write uv.lock again after a change of pyproject.toml, or with the newest versions' \
		'make -C fork-maintenance standalone-document' \
		'    Write the APT packages of distros.toml into docs/standalone.md'

# The parts do not depend on each other: separate calls can run them at the same time.
check: dev-venv-check artifact-boundary ci-layout-check $(CHECKS)

check-static:
	@$(PYTHON) -m py_compile $(AUTOMATION_PYTHON)
	@bash -n $(AUTOMATION_SHELL)
	@for manifest in stacks/*.toml; do \
		test -e "$$manifest" || continue; \
		slug=$$(basename "$$manifest" .toml); \
		$(PYTHON) infra/upstream-tests/selection.py \
			--lab-root "$(AUTOMATION_ROOT)" --selection "stacks/$$slug" validate; \
	done
	@$(CONTRIB) case-list >/dev/null

check-contrib: contributor-tests

check-tools:
	@$(PYTHON) tools/test_typecheck.py
	@$(PYTHON) tools/test_retry.py
	@$(PYTHON) tools/test_case_review.py
	@$(PYTHON) tools/test_downloads.py
	@$(PYTHON) tools/test_artifacts.py
	@$(PYTHON) tools/test_knowledge.py
	@$(PYTHON) tools/test_workspace.py
	@$(PYTHON) tools/test_background_job.py
	@$(PYTHON) tools/test_runtime_audit.py
	@PYTHONPATH="$(AUTOMATION_ROOT)/tools" $(PYTHON) tools/test_container_payload.py
	@PYTHONPATH="$(AUTOMATION_ROOT)/tools" $(PYTHON) tools/test_podman_policy.py
	@PYTHONPATH="$(AUTOMATION_ROOT)/tools" $(PYTHON) tools/test_package_version.py
	@$(PYTHON) tools/test_dev_environment.py

check-standalone:
	@PYTHONPATH="$(AUTOMATION_ROOT)/tools:$(STANDALONE)" $(PYTHON) infra/standalone/test_standalone.py
	@PYTHONPATH="$(AUTOMATION_ROOT)/tools:$(STANDALONE)" $(PYTHON) infra/standalone/test_release.py

check-live: dev-venv-check
	@"$(LIVE_PYTHON)" -m unittest discover -s infra/live -p 'test_*.py'

check-upstream-runner:
	@$(PYTHON) -m unittest discover -s infra/upstream-tests -p 'test_*.py'

lint: dev-venv-check
	@$(RUFF) check tools infra cases

typecheck: dev-venv-check
	@"$(LIVE_PYTHON)" tools/typecheck.py

contributor-tests:
	@$(PYTHON) tools/test_contrib.py

artifact-tests:
	@$(PYTHON) tools/test_artifacts.py
	@$(PYTHON) tools/test_knowledge.py
	@$(PYTHON) tools/test_contrib.py CycleCleanupTest

artifacts-clean-plan:
	@$(PYTHON) tools/artifacts.py plan

artifacts-clean:
	@$(PYTHON) tools/artifacts.py clean

artifacts-check:
	@$(PYTHON) tools/artifacts.py check

knowledge-new:
	@test -n "$(SESSION)" || { printf 'SESSION is required\n' >&2; exit 2; }
	@$(PYTHON) tools/knowledge.py new

knowledge-index:
	@$(PYTHON) tools/knowledge.py index

knowledge-check:
	@$(PYTHON) tools/knowledge.py check

artifacts-close-plan:
	@$(PYTHON) tools/artifacts.py close-plan

artifacts-close:
	@$(PYTHON) tools/artifacts.py close

artifacts-close-check:
	@$(PYTHON) tools/artifacts.py close-check

workspace-list workspace-clean workspace-orphans:
	@$(PYTHON) tools/workspace.py $(patsubst workspace-%,%,$@)

artifact-boundary:
	@$(CONTRIB) doctor >/dev/null

clean:
	@find tools infra cases -type f -path '*/__pycache__/*' -delete
	@find tools infra cases -depth -type d -name __pycache__ -empty -delete

doctor: dev-venv-check
	@$(CONTRIB) doctor
	@$(LIVE_JOB) doctor

dev-venv:
	@$(DEV_ENVIRONMENT) sync

dev-venv-upgrade:
	@$(DEV_ENVIRONMENT) upgrade

dev-venv-check:
	@$(DEV_ENVIRONMENT) check >/dev/null

list:
	@$(CONTRIB) case-list

repo-status:
	@$(CONTRIB) repo-status

repo-sync:
	@$(CONTRIB) repo-sync

master-update:
	@$(CONTRIB) master-update

develop-rebase:
	@$(CONTRIB) develop-rebase

objects-backfill:
	@$(CONTRIB) objects-backfill

patch-start-check:
	@$(CONTRIB) patch-start-check

isolated-start-check:
	@$(CONTRIB) isolated-start-check

ci-layout-check:
	@$(CONTRIB) ci-layout-check

ci-prepare:
	@$(CONTRIB) ci-prepare

ci-master-sync:
	@$(CONTRIB) ci-master-sync

ci-upstream-tests:
	@test -z "$${XPRA_DOWNLOADS:-}" || $(PYTHON) tools/downloads.py begin
	@preflight="$$( $(CONTRIB) ci-prepare )"; \
		printf '%s\n' "$$preflight"; \
		source_commit="$$(sed -n 's/^source_commit=//p' <<<"$$preflight")"; \
		[[ "$$source_commit" =~ ^[0-9a-f]{40}$$ ]]; \
		$(MAKE) --no-print-directory -C "$(UPSTREAM_TESTS)" ci \
			SELECTION=stacks/develop PATCH_MODE=patched \
			SOURCE_REMOTE=origin SOURCE_COMMIT="$$source_commit"

ci-standalone-test ci-standalone-throttled:
	@test -z "$${XPRA_DOWNLOADS:-}" || $(PYTHON) tools/downloads.py begin
	@$(CONTRIB) ci-test-prepare
	@$(PYTHON) $(STANDALONE)/release.py $(patsubst ci-standalone-%,%,$@)

ci-standalone-build:
	@test -z "$${XPRA_DOWNLOADS:-}" || $(PYTHON) tools/downloads.py begin
	@$(CONTRIB) ci-standalone-prepare
	@$(PYTHON) $(STANDALONE)/release.py build

ci-live-test:
	@test -z "$${XPRA_DOWNLOADS:-}" || $(PYTHON) tools/downloads.py begin
	@$(CONTRIB) ci-test-prepare
	@$(PYTHON) tools/dev_environment.py sync --install-uv
	@$(PYTHON) $(STANDALONE)/release.py live

ci-downloads-finish:
	@$(PYTHON) tools/downloads.py finish "$${XPRA_CI_DOWNLOADS}" --status "$${XPRA_CI_STATUS}" --keep-days "$${XPRA_CI_KEEP_DAYS}"

ci-downloads-clean:
	@$(PYTHON) tools/downloads.py clean

ci-standalone-assemble:
	@$(CONTRIB) ci-standalone-prepare
	@$(PYTHON) $(STANDALONE)/release.py assemble

ci-standalone-release:
	@$(CONTRIB) ci-standalone-prepare
	@$(PYTHON) $(STANDALONE)/release.py publish

develop-check land-check:
	@$(CONTRIB) $@

case-name-check:
	@[[ "$${XPRA_FORK_CASE}" =~ ^[a-z0-9]+(-[a-z0-9]+)*$$ ]] || { \
		printf 'CASE must be a lowercase behavior slug\n' >&2; exit 2; \
	}

stack-name-check:
	@[[ "$${XPRA_FORK_STACK}" =~ ^[a-z0-9]+(-[a-z0-9]+)*$$ ]] || { \
		printf 'STACK must be a lowercase behavior slug\n' >&2; exit 2; \
	}

selector-check:
	@case "$${XPRA_FORK_CASE:+case}:$${XPRA_FORK_STACK:+stack}" in \
		case:|:stack) ;; \
		*) printf 'set exactly one of CASE or STACK\n' >&2; exit 2 ;; \
	esac
	@$(PYTHON) infra/upstream-tests/selection.py \
		--lab-root "$(AUTOMATION_ROOT)" --selection "$${XPRA_FORK_SELECTOR}" validate

optional-selector-check:
	@case "$${XPRA_FORK_CASE:+case}:$${XPRA_FORK_STACK:+stack}" in \
		:|case:|:stack) ;; \
		*) printf 'set at most one of CASE or STACK\n' >&2; exit 2 ;; \
	esac
	@if [[ -n "$${XPRA_FORK_SELECTOR}" ]]; then \
		$(PYTHON) infra/upstream-tests/selection.py \
			--lab-root "$(AUTOMATION_ROOT)" --selection "$${XPRA_FORK_SELECTOR}" validate; \
	fi

case-list:
	@$(CONTRIB) case-list

case-new case-show case-commit case-check case-promotable case-drop: case-name-check
	@$(CONTRIB) $@ "$${XPRA_FORK_CASE}"

case-review-result: case-name-check
	@test -n "$(LIST)" -a -n "$(TEXT)" || { printf 'LIST and TEXT are required\n' >&2; exit 2; }
	@$(PYTHON) tools/case_review.py "$(LIST)" "$${XPRA_FORK_CASE}" "$(TEXT)"

develop-squash:
	@$(CONTRIB) develop-squash

stack-check: stack-name-check
	@$(CONTRIB) $@ "$${XPRA_FORK_STACK}"

cycle-name-check:
	@[[ "$(CYCLE)" =~ ^[a-z0-9]+(-[a-z0-9]+)*$$ ]] || { \
		printf 'CYCLE must use lowercase words separated by single hyphens\n' >&2; exit 2; \
	}

cycle-clean-plan: cycle-name-check
	@$(CONTRIB) cycle-clean-plan "$(CYCLE)"

cycle-clean: cycle-name-check
	@[[ "$(CONFIRM)" =~ ^[0-9a-f]{64}$$ ]] || { \
		printf 'CONFIRM must be the SHA-256 printed by cycle-clean-plan\n' >&2; exit 2; \
	}
	@$(CONTRIB) cycle-clean "$(CYCLE)" --confirm "$(CONFIRM)"

run-name-check:
	@[[ "$${XPRA_FORK_RUN}" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$$ ]] || { \
		printf 'RUN must contain only letters, digits, dot, underscore, and dash\n' >&2; exit 2; \
	}

image-run-name-check:
	@[[ "$${XPRA_FORK_IMAGE_RUN}" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$$ ]] || { \
		printf 'IMAGE_RUN must contain only letters, digits, dot, underscore, and dash\n' >&2; exit 2; \
	}

test-target-check:
	@case "$${XPRA_FORK_TARGET}" in \
		versions|patch-check|focused|focused-cython|focused-no-compat|quarantine|quarantine-cython|quarantine-no-compat|wayland|libyuv|full|full-cython|full-no-compat) ;; \
		*) printf 'unsupported TARGET: %s\n' "$${XPRA_FORK_TARGET}" >&2; exit 2 ;; \
	esac
	@case "$${XPRA_FORK_PATCH_MODE}" in clean|tests-only|patched) ;; \
		*) printf 'PATCH_MODE must be clean, tests-only, or patched\n' >&2; exit 2 ;; \
	esac

live-options-check:
	@$(PYTHON) infra/live/profiles.py \
		"$${XPRA_FORK_APPLICATION}" "$${XPRA_FORK_LIFECYCLE}" \
		"$${XPRA_FORK_ENCODING}" "$${XPRA_FORK_H264_CLIENT_POLICY}" \
		"$${XPRA_FORK_ALPHA_SCENARIOS}" "$${XPRA_FORK_NETWORK_PROFILE}" \
		--selection "$${XPRA_FORK_SELECTOR}" --lab-root "$(AUTOMATION_ROOT)"

live-profile-list:
	@$(LIVE_CONFIG) list-profiles

test-image:
	@$(MAKE) --no-print-directory -C "$(UPSTREAM_TESTS)" image \
		IMAGE_TAG_SUFFIX="$(IMAGE_TAG_SUFFIX)"

test-image-cache-remove:
	@$(MAKE) --no-print-directory -C "$(UPSTREAM_TESTS)" image-remove \
		IMAGE_TAG_SUFFIX="$(IMAGE_TAG_SUFFIX)"

test-image-start test-image-status test-image-logs test-image-wait test-image-collect \
test-image-remove test-image-abort: image-run-name-check
	@$(MAKE) --no-print-directory -C "$(UPSTREAM_TESTS)" \
		image-background-$(patsubst test-image-%,%,$@) \
		IMAGE_BACKGROUND_NAME="$${XPRA_FORK_IMAGE_RUN}" \
		IMAGE_TAG_SUFFIX="$(IMAGE_TAG_SUFFIX)"

test-versions:
	@$(MAKE) --no-print-directory -C "$(UPSTREAM_TESTS)" versions

test-start: isolated-start-check selector-check run-name-check test-target-check
	@$(MAKE) --no-print-directory -C "$(UPSTREAM_TESTS)" background-start \
		SELECTION="$${XPRA_FORK_SELECTOR}" PATCH_MODE="$${XPRA_FORK_PATCH_MODE}" \
		BACKGROUND_TARGET="$${XPRA_FORK_TARGET}" BACKGROUND_NAME="$${XPRA_FORK_RUN}"

test-status test-logs test-wait test-collect test-remove test-abort: run-name-check
	@$(MAKE) --no-print-directory -C "$(UPSTREAM_TESTS)" \
		background-$(patsubst test-%,%,$@) BACKGROUND_NAME="$${XPRA_FORK_RUN}"

test-patch-check test-focused test-focused-cython test-focused-no-compat \
test-quarantine test-quarantine-cython \
test-quarantine-no-compat test-wayland test-libyuv test-full test-full-cython \
test-full-no-compat:
	@$(MAKE) --no-print-directory test-start TARGET="$(patsubst test-%,%,$@)"

live-stack-policy-check:
	@test -z "$${XPRA_FORK_CASE}" && test "$${XPRA_FORK_STACK}" = develop \
		&& test "$${XPRA_FORK_PATCH_MODE}" = patched || { \
		printf '%s\n' 'all live tests require STACK=develop PATCH_MODE=patched and no CASE on both endpoints' >&2; \
		exit 2; \
	}

live-start: live-stack-policy-check isolated-start-check selector-check run-name-check live-options-check
	@set -- $(LIVE_JOB) start "$${XPRA_FORK_RUN}" \
		--application "$${XPRA_FORK_APPLICATION}" \
		--encoding "$${XPRA_FORK_ENCODING}" \
		--h264-client-policy "$${XPRA_FORK_H264_CLIENT_POLICY}" \
		--lifecycle "$${XPRA_FORK_LIFECYCLE}" \
		--alpha-scenarios "$${XPRA_FORK_ALPHA_SCENARIOS}" \
		--network-profile "$${XPRA_FORK_NETWORK_PROFILE}" \
		--selection "$${XPRA_FORK_SELECTOR}"; \
	if [[ -n "$${XPRA_FORK_RENDER_NODE}" ]]; then set -- "$$@" --render-node "$${XPRA_FORK_RENDER_NODE}"; fi; \
	if [[ -n "$${XPRA_FORK_ZED_DIRECTORY}" ]]; then set -- "$$@" --zed-directory "$${XPRA_FORK_ZED_DIRECTORY}"; fi; \
	if [[ -n "$${XPRA_FORK_CPUS}" ]]; then set -- "$$@" --cpus "$${XPRA_FORK_CPUS}"; fi; \
	"$$@"

live-all: live-stack-policy-check isolated-start-check selector-check run-name-check dev-venv-check
	@set -- $(LIVE_SUITE) run "$${XPRA_FORK_RUN}" \
		--network-profile "$${XPRA_FORK_NETWORK_PROFILE}"; \
	if [[ -n "$${XPRA_FORK_RENDER_NODE}" ]]; then set -- "$$@" --render-node "$${XPRA_FORK_RENDER_NODE}"; fi; \
	if [[ -n "$${XPRA_FORK_ZED_DIRECTORY}" ]]; then set -- "$$@" --zed-directory "$${XPRA_FORK_ZED_DIRECTORY}"; fi; \
	if [[ -n "$${XPRA_FORK_LIVE_FROM}" ]]; then set -- "$$@" --from "$${XPRA_FORK_LIVE_FROM}"; fi; \
	if [[ -n "$${XPRA_FORK_CPUS}" ]]; then set -- "$$@" --cpus "$${XPRA_FORK_CPUS}"; fi; \
	if [[ -n "$${XPRA_FORK_LIVE_JOBS}" ]]; then set -- "$$@" --jobs "$${XPRA_FORK_LIVE_JOBS}"; fi; \
	"$$@"

live-without-gpu: live-stack-policy-check isolated-start-check selector-check run-name-check dev-venv-check
	@set -- $(LIVE_SUITE) without-gpu "$${XPRA_FORK_RUN}" --gate "$${XPRA_FORK_LIVE_GATE}" \
		--network-profile "$${XPRA_FORK_NETWORK_PROFILE}"; \
	if [[ -n "$${XPRA_FORK_ZED_DIRECTORY}" ]]; then set -- "$$@" --zed-directory "$${XPRA_FORK_ZED_DIRECTORY}"; fi; \
	if [[ -n "$${XPRA_FORK_CPUS}" ]]; then set -- "$$@" --cpus "$${XPRA_FORK_CPUS}"; fi; \
	if [[ -n "$${XPRA_FORK_LIVE_JOBS}" ]]; then set -- "$$@" --jobs "$${XPRA_FORK_LIVE_JOBS}"; fi; \
	"$$@"

live-suite-check: live-stack-policy-check run-name-check dev-venv-check
	@$(LIVE_SUITE) check "$${XPRA_FORK_RUN}"

live-log-audit: run-name-check dev-venv-check
	@$(LIVE_LOG_AUDIT) "$${XPRA_FORK_RUN}"

live-status live-logs live-wait live-collect live-remove live-abort: run-name-check
	@$(LIVE_JOB) $(patsubst live-%,%,$@) "$${XPRA_FORK_RUN}"

live-rgb:
	@$(MAKE) --no-print-directory live-start \
		APPLICATION=zed LIFECYCLE=application-exit ENCODING=rgb \
		H264_CLIENT_POLICY=strict ALPHA_SCENARIOS=default

live-h264:
	@$(MAKE) --no-print-directory live-start \
		APPLICATION=zed LIFECYCLE=application-exit ENCODING=h264 \
		H264_CLIENT_POLICY=adaptive-alpha ALPHA_SCENARIOS=default

live-xpra-detach:
	@$(MAKE) --no-print-directory live-start \
		APPLICATION=gtk LIFECYCLE=detach ENCODING=rgb \
		H264_CLIENT_POLICY=strict ALPHA_SCENARIOS=default

live-xpra-transport-loss:
	@$(MAKE) --no-print-directory live-start \
		APPLICATION=gtk LIFECYCLE=transport-loss ENCODING=rgb \
		H264_CLIENT_POLICY=strict ALPHA_SCENARIOS=default

live-xpra-hardware:
	@$(MAKE) --no-print-directory live-start \
		APPLICATION=hardware LIFECYCLE=application-exit ENCODING=h264 \
		H264_CLIENT_POLICY=adaptive-alpha ALPHA_SCENARIOS=default

$(LIVE_EXCHANGED_TARGETS): live-debian-server-%:
	@$(MAKE) --no-print-directory live-$* \
		STANDALONE_SERVER_RUN="$(STANDALONE_CLIENT_RUN)" STANDALONE_CLIENT_RUN="$(STANDALONE_SERVER_RUN)"

live-xpra-opengl-hardware:
	@$(MAKE) --no-print-directory live-start \
		APPLICATION=opengl LIFECYCLE=application-exit ENCODING=h264 \
		H264_CLIENT_POLICY=adaptive-alpha ALPHA_SCENARIOS=default

live-wayland-keyboard:
	@$(MAKE) --no-print-directory live-start \
		APPLICATION=keyboard LIFECYCLE=application-exit ENCODING=rgb \
		H264_CLIENT_POLICY=strict ALPHA_SCENARIOS=default

live-x11-clipboard:
	@$(MAKE) --no-print-directory live-start \
		APPLICATION=clipboard LIFECYCLE=application-exit ENCODING=rgb \
		H264_CLIENT_POLICY=strict ALPHA_SCENARIOS=default

live-wayland-subsurface:
	@$(MAKE) --no-print-directory live-start \
		APPLICATION=subsurface LIFECYCLE=application-exit ENCODING=rgb \
		H264_CLIENT_POLICY=strict ALPHA_SCENARIOS=default

live-wayland-programs:
	@$(MAKE) --no-print-directory live-start \
		APPLICATION=programs LIFECYCLE=application-exit ENCODING=rgb \
		H264_CLIENT_POLICY=strict ALPHA_SCENARIOS=default

live-wayland-programs-opengl:
	@$(MAKE) --no-print-directory live-start \
		APPLICATION=programs LIFECYCLE=application-exit ENCODING=rgb \
		H264_CLIENT_POLICY=strict-opengl ALPHA_SCENARIOS=default

standalone-build-check:
	@[[ "$${XPRA_FORK_BUILD}" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$$ ]] || { \
		printf 'BUILD must be the RUN of a collected standalone build\n' >&2; exit 2; \
	}

standalone-start: isolated-start-check run-name-check
	@$(STANDALONE_JOB) start "$${XPRA_FORK_RUN}" --distro "$${XPRA_FORK_DISTRO}" $(if $(SCRATCH),--scratch)

standalone-check: standalone-build-check run-name-check
	@$(STANDALONE_JOB) check "$${XPRA_FORK_RUN}" --build "$${XPRA_FORK_BUILD}" --only "$${XPRA_FORK_ONLY}" \
		$(if $(strip $(THROTTLE)),--throttle "$${XPRA_FORK_THROTTLE}") \
		$(if $(strip $(CASE)),--case "$${XPRA_FORK_CASE}" --mode "$${XPRA_FORK_PATCH_MODE}")

standalone-compare: standalone-build-check run-name-check
	@$(STANDALONE_JOB) compare "$${XPRA_FORK_BUILD}" "$${XPRA_FORK_RUN}"

standalone-status standalone-logs standalone-wait standalone-collect standalone-remove standalone-abort: run-name-check
	@$(STANDALONE_JOB) $(patsubst standalone-%,%,$@) "$${XPRA_FORK_RUN}"

standalone-local: isolated-start-check
	@$(STANDALONE_JOB) local --distro "$${XPRA_FORK_DISTRO}"

standalone-lock:
	@$(STANDALONE_JOB) lock

standalone-lock-upgrade:
	@$(STANDALONE_JOB) lock --upgrade

standalone-document:
	@$(STANDALONE_JOB) document

standalone-outdated:
	@$(PYTHON) $(STANDALONE)/outdated.py
