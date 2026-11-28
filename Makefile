# =============================================================================
#  sts2-multiplayer-statistics — タスクランナー
#  ターゲット一覧は `make help`
# =============================================================================

MOD_DIR        := mod
TEST_DIR       := mod.tests
BACKEND_DIR    := backend
WEB_DIR        := web
EMBED_DIR      := $(BACKEND_DIR)/internal/static/dist

# .env から STS2_MODS_DIR を取り出す（mod-use-local/public で使う）
ENV_FILE       := .env
STS2_MODS_DIR  := $(shell test -f $(ENV_FILE) && \
                  grep -E '^export STS2_MODS_DIR=' $(ENV_FILE) | sed -E 's/^[^"]*"([^"]*)".*/\1/' | \
                  sed -E "s|\\\$$HOME|$(HOME)|g")
CONFIG_FILE     := $(STS2_MODS_DIR)/StsStats/config.json
LOCAL_BACKEND_URL := http://localhost:8080

LOG_PATH       := $(HOME)/Library/Application Support/SlayTheSpire2/sts_stats.jsonl
DOCKER_IMAGE   := sts2stats
DOCKER_DATA_DIR := $(PWD)/.docker-data

.PHONY: help all test build install log verify-game-api \
        mod-use-local mod-use-public \
        backend-dev backend-test \
        web-dev web-dev-prod \
        app-build app-run \
        docker-build docker-run \
        dump-catalog deploy deploy-evaluator

# 個人の PC だけで使うターゲットは Makefile.local に置く (git 管理しない)。
-include Makefile.local

help:
	@echo "make all              mod テスト → ビルド → インストール"
	@echo "make test             mod のユニットテスト"
	@echo "make log              JSONL ログを tail -f"
	@echo "make verify-game-api  ゲーム更新後: mod が依存する sts2.dll のメンバー・patch 引数を確認"
	@echo ""
	@echo "make mod-use-local    mod を localhost:8080 に向ける"
	@echo "make mod-use-public   mod を公開バックエンドに戻す"
	@echo ""
	@echo "make backend-dev      Go 開発サーバ起動 (:8080)"
	@echo "make backend-test     Go ユニットテスト"
	@echo "make web-dev          Vite dev server (:5173)"
	@echo "make web-dev-prod     上記 + 本番のデータを読む (http://localhost:5173/s/<セッションID>)"
	@echo ""
	@echo "make app-build        web → backend embed → 単一バイナリ"
	@echo "make app-run          上記 + 起動"
	@echo ""
	@echo "make docker-build     コンテナイメージ生成"
	@echo "make docker-run       :8080 で起動 (./.docker-data に永続化)"
	@echo ""
	@echo "make deploy           backend のテストと web の型チェックの後、公開サーバ (Fly.io) にデプロイ"
	@echo "                      (flyctl を入れて flyctl auth login しておく。イメージは Fly.io 側でビルドする)"
	@echo "make deploy-evaluator 評価サーバーの試験の後、評価サーバー (Fly.io の sts2stats-eval) にデプロイ"
	@echo ""
	@echo "make dump-catalog [LANG=ja]  STS2 アップデート時にカタログ更新"
	@echo "                              → STS2 を起動してランを 1 つ開始 → mod が dump"
	@echo "                              → web/public/catalog.\$$LANG.json にコピー"

# --- mod ----------------------------------------------------------------------

all: test build install

test:
	cd $(TEST_DIR) && dotnet test --logger "console;verbosity=minimal"

build:
	cd $(MOD_DIR) && bash build.sh

install: build
	cd $(MOD_DIR) && bash install.sh

log:
	tail -f "$(LOG_PATH)"

# ゲーム更新時: mod が依存する sts2.dll のメンバーと patch の引数の結び付きを確認する (docs/operations.md)
verify-game-api: build
	@set -e; . ./$(ENV_FILE); \
	cd tools/verify-game-api && dotnet run -v q -- "$$STS2_DATA_DIR" ../../$(MOD_DIR)/dist/StsStats.dll ../../$(MOD_DIR)/src/ModEntry.cs members.txt

# --- mod 接続先切替（config.json の有無で制御） ------------------------------

mod-use-local:
	@test -n "$(STS2_MODS_DIR)" || (echo "STS2_MODS_DIR not set in .env" && exit 1)
	@echo '{ "backend_url": "$(LOCAL_BACKEND_URL)" }' > "$(CONFIG_FILE)"
	@echo "→ $(LOCAL_BACKEND_URL)（次回ゲーム起動時から反映）"

mod-use-public:
	@test -n "$(STS2_MODS_DIR)" || (echo "STS2_MODS_DIR not set in .env" && exit 1)
	@rm -f "$(CONFIG_FILE)"
	@echo "→ 公開バックエンド（次回ゲーム起動時から反映）"

# --- backend / web ------------------------------------------------------------

# 手元で動かすときのログインの cookie の署名の鍵 (開発専用。本番は Fly.io の secrets の AUTH_COOKIE_KEY)
DEV_AUTH_COOKIE_KEY := 6465762d6f6e6c792d6b65792d6e6f742d666f722d70726f64756374696f6e21
# 手元では Steam に問い合わせが通らないので、フレンドに公開したページは本人以外に見えない
DEV_STEAM_WEB_API_KEY := dev-only-not-a-real-key

backend-dev:
	cd $(BACKEND_DIR) && AUTH_COOKIE_KEY=$(DEV_AUTH_COOKIE_KEY) STEAM_WEB_API_KEY=$(DEV_STEAM_WEB_API_KEY) go run ./cmd/server

backend-test:
	cd $(BACKEND_DIR) && go test ./...

web-dev:
	cd $(WEB_DIR) && npm run dev

web-dev-prod:
	cd $(WEB_DIR) && API_TARGET=https://sts2stats.fly.dev npm run dev

# --- 統合バイナリ -------------------------------------------------------------
# web をビルドして backend の embed 配下に同期、go build で単一バイナリ生成。

app-build:
	cd $(WEB_DIR) && npm run build
	@find $(EMBED_DIR) -mindepth 1 ! -name '.gitignore' -exec rm -rf {} + 2>/dev/null || true
	@cp -R $(WEB_DIR)/dist/. $(EMBED_DIR)/
	cd $(BACKEND_DIR) && go build -o bin/server ./cmd/server

app-run: app-build
	AUTH_COOKIE_KEY=$(DEV_AUTH_COOKIE_KEY) STEAM_WEB_API_KEY=$(DEV_STEAM_WEB_API_KEY) $(BACKEND_DIR)/bin/server

# --- Docker -------------------------------------------------------------------

docker-build:
	docker build -t $(DOCKER_IMAGE):dev .

docker-run: docker-build
	mkdir -p $(DOCKER_DATA_DIR)
	docker run --rm --name $(DOCKER_IMAGE) \
		-p 8080:8080 \
		-e AUTH_COOKIE_KEY=$(DEV_AUTH_COOKIE_KEY) \
		-e STEAM_WEB_API_KEY=$(DEV_STEAM_WEB_API_KEY) \
		-v $(DOCKER_DATA_DIR):/data \
		$(DOCKER_IMAGE):dev

# --- catalog dump (STS2 アップデート時のみ) -----------------------------------
# 手順:
#   1. STS2 のゲーム内設定で言語を LANG (デフォルト ja) にしておく
#   2. `make dump-catalog [LANG=ja]` を実行
#   3. プロンプト指示通り STS2 を起動してランを 1 階だけでも開始
#   4. STS2 を閉じる
#   5. このターゲットが mod の dump 出力に今のカタログにだけある項目を足して web/public/catalog.$LANG.json に書き出す
#   6. `git diff web/public/catalog.$LANG.json` で内容確認 → commit

LANG ?= ja
DUMP_SRC := $(STS2_MODS_DIR)/StsStats/catalog-dump.json
DUMP_DST := $(WEB_DIR)/public/catalog.$(LANG).json

dump-catalog:
	@test -n "$(STS2_MODS_DIR)" || (echo "STS2_MODS_DIR not set in .env" && exit 1)
	@echo "=== カタログ更新ワークフロー (lang=$(LANG)) ==="
	@echo ""
	@echo "1. STS2 のゲーム内言語を [$(LANG)] に設定済か確認してください"
	@touch "$(STS2_MODS_DIR)/StsStats/dump-catalog"
	@rm -f "$(DUMP_SRC)"
	@echo "2. STS2 を (再) 起動してください (mod フォルダに dump-catalog を置いたので、Steam から普通に起動して OK)"
	@echo "3. 新規ランを 1 階 (Neow まで) 進めてください"
	@echo "4. STS2 を閉じてください"
	@echo "5. ここで Enter を押してください"
	@read _
	@rm -f "$(STS2_MODS_DIR)/StsStats/dump-catalog"
	@test -f "$(DUMP_SRC)" || (echo "❌ dump file not found: $(DUMP_SRC)" && echo "   → mod が install されてるか / STS2 を再起動したか / Neow まで進めたか確認" && exit 1)
	@mkdir -p $(WEB_DIR)/public
	@node tools/merge-catalog.mjs "$(DUMP_SRC)" "$(DUMP_DST)" "$(DUMP_DST)"
	@echo ""
	@echo "✅ コピー完了: $(DUMP_DST)"
	@echo ""
	@wc -c "$(DUMP_DST)" | awk '{printf "  raw size:  %s bytes\n", $$1}'
	@gzip -c "$(DUMP_DST)" | wc -c | awk '{printf "  gzip size: %s bytes\n", $$1}'
	@echo ""
	@echo "次:"
	@echo "  git diff $(DUMP_DST)"
	@echo "  git add $(DUMP_DST) && git commit -m 'chore: update catalog ($(LANG)) for STS2 v...'"
	@echo "  make deploy"


# --- 公開サーバ (Fly.io) へのデプロイ -------------------------------------------
# 設定は fly.toml。--remote-only で Fly.io 側の builder がイメージを作るので、手元に Docker は要らない。

FLYCTL ?= $(shell command -v flyctl 2>/dev/null || echo $(HOME)/.fly/bin/flyctl)

deploy: backend-test
	cd $(WEB_DIR) && npm run check
	@for k in AUTH_COOKIE_KEY STEAM_WEB_API_KEY; do $(FLYCTL) secrets list -a sts2stats | grep -q $$k || \
		{ echo "Fly.io の secrets に $$k がありません (無いとサーバが起動しない)。docs/operations.md の手順で入れてください"; exit 1; }; done
	$(FLYCTL) deploy --remote-only

# 評価サーバー (docs/spec/card-evaluation.md)。ONNX のモデルはリポジトリに入れないので、手元の evaluator/models/ にあるものをイメージに入れる。
# インターネット向けの IP は割り当てない (backend から Fly の内部ネットワークで呼ぶ)。
# エンシェントの評価のように、backend が評価サーバーに新しい種類の event を送る変更では、backend より先にこちらをデプロイする。
deploy-evaluator:
	@for m in $$(cd evaluator && python3 -c 'import json; print(" ".join(e["file"] for e in json.load(open("models/manifest.json")).values()))'); do \
		test -f evaluator/models/$$m || { echo "evaluator/models/$$m がありません (evaluator/README.md「モデルの作り方」)"; exit 1; }; done
	cd evaluator && .venv/bin/python -m unittest discover -s tests -t .
	cd evaluator && $(FLYCTL) deploy --remote-only --no-public-ips
