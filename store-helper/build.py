"""Build the helper against a private, verified copy of its pinned Store client."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent
MODULE = "github.com/majd/ipatool/v2"
VERSION = "v2.8.1"
SUM = "h1:iTBIEB5pI6gYIuLgAO2Yoch49fGMrrRs0PD2B2sDvQA="
BRIDGES = {
    "storefront.go.in": "pkg/appstore/returny_storefront.go",
    "bundle_library.go.in": "internal/sap/unicorn/returny_bundle.go",
    "unicorn_darwin.go.in": "internal/sap/unicorn/returny_native_darwin.go",
    "appstore_darwin.go.in": "pkg/appstore/returny_native_darwin.go",
    "install_download.go.in": "pkg/appstore/returny_install_download.go",
    "offer.go.in": "pkg/appstore/returny_offer.go",
    "install_download_test.go.in": "pkg/appstore/returny_install_download_test.go",
    "history_test.go.in": "pkg/appstore/returny_history_test.go",
    "login_test.go.in": "pkg/appstore/returny_login_test.go",
    "history_context.go.in": "pkg/appstore/returny_history_context.go",
    "transfer_url_test.go.in": "internal/store/emulator/returny_transfer_url_test.go",
}


def prepare_login(upstream):
    # Keep the Store client's initial retry for -5000. Classify only its final
    # response, before the upstream parser discards the failure type.
    patch_source(upstream / "pkg/appstore/appstore_login.go", {
        'ErrAuthCodeRequired = errors.New("auth code is required")':
            'ErrAuthCodeRequired = errors.New("auth code is required")\n'
            '\tErrReturnyCredentialsRejected = errors.New("credentials rejected")\n'
            '\tErrReturnyUnverifiedCode = errors.New("verification not completed")',
        '} else if res.Data.FailureType == "" && res.Data.CustomerMessage == CustomerMessageBadLogin {':
            '} else if res.Data.FailureType == FailureTypeInvalidCredentials {\n'
            '\t\tif authCode == "" { err = ErrReturnyCredentialsRejected } else { err = ErrReturnyUnverifiedCode }\n'
            '\t} else if res.Data.FailureType == "" && res.Data.CustomerMessage == CustomerMessageBadLogin {',
        'errors.New("apple did not complete verification; try a fresh 2FA code")':
            'ErrReturnyUnverifiedCode',
    })


def prepare_download(upstream):
    source = upstream / "pkg/appstore/appstore_download.go"
    patches = {
        "type DownloadInput struct {\n":
            "type DownloadInput struct {\n\tReturnyInstall bool\n\tReturnyCheckOffer bool\n",
        "type DownloadOutput struct {\n":
            "type DownloadOutput struct {\n\tReturnyVersion string\n",
        "if res.Data.FailureType == FailureTypePasswordTokenExpired ||":
            "if input.ReturnyCheckOffer {\n"
            "\t\tif err := returnyOfferStatus(res); err != nil { return DownloadOutput{}, err }\n"
            "\t}\n\tif res.Data.FailureType == FailureTypePasswordTokenExpired ||",
        "item := res.Data.Items[0]":
            "if input.ReturnyCheckOffer {\n"
            "\t\toffer, err := returnyOffer(input.App, res, resolvedPlatform)\n"
            "\t\tif err != nil || !input.ReturnyInstall { return offer, err }\n"
            "\t}\n\titem := res.Data.Items[0]",
        "if err := t.downloadFile(input.Context, item.URL, tmpPath, input.Progress); err != nil {":
            "transfer := t.downloadFile\n"
            "\tif input.ReturnyInstall {\n"
            "\t\ttransfer = t.returnyDownloadFile\n"
            "\t\titem.ArtworkURL = \"\" // The installation flow does not display an iTunes cover.\n"
            "\t}\n"
            "\tif err := transfer(input.Context, item.URL, tmpPath, input.Progress); err != nil {",
    }
    patch_source(source, patches)
    # All IPA reads (full, range, fallback) and every redirect use this
    # transport check immediately before the request goes out.
    patch_source(upstream / "internal/store/emulator/client.go", {
        'return host != "" && (value.Scheme == "https" || value.Scheme == "http")':
            'return host != "" && value.Scheme == "https"',
    })


def prepare_history(upstream):
    source = upstream / "pkg/appstore/appstore_owned_apps.go"
    patches = {
        'import (\n': 'import (\n\t"context"\n',
        "type OwnedAppsInput struct {\n":
            "type OwnedAppsInput struct {\n\tReturnyAll bool\n\tReturnyContext context.Context\n",
        "input, err := normalizeOwnedAppsInput(input)":
            "if input.ReturnyContext != nil { t = t.returnyHistoryClient(input.ReturnyContext) }\n"
            "\tinput, err := normalizeOwnedAppsInput(input)",
        "pageApps := ownedAppsPage(apps, input.Page, input.Limit)":
            "pageApps := apps\n"
            "\tif !input.ReturnyAll {\n"
            "\t\tpageApps = ownedAppsPage(apps, input.Page, input.Limit)\n"
            "\t}",
    }
    patch_source(source, patches)
    signer = upstream / "pkg/appstore/action_signer.go"
    patch_source(signer, {
        "func frameworkActionSignerFactory(client http.Executor) ActionSignerFactory {":
            "func frameworkActionSignerFactory(client http.Executor) ActionSignerFactory {\n"
            "\treturn frameworkActionSignerFactoryContext(context.Background(), client)\n}\n\n"
            "func frameworkActionSignerFactoryContext(ctx context.Context, client http.Executor) ActionSignerFactory {",
        "sap.NewSigner(context.Background(),": "sap.NewSigner(ctx,",
    })


def patch_source(source, patches):
    data = source.read_text()
    for before, after in patches.items():
        if data.count(before) != 1:
            raise SystemExit(f"Unexpected pinned implementation in {source.name}")
        data = data.replace(before, after)
    source.chmod(0o644)
    source.write_text(data)


def main():
    args = sys.argv[1:]
    if not args or args[0] not in {"build", "test", "vet"}:
        raise SystemExit("Usage: python3 build.py {build|test|vet} [Go arguments]")
    if "-o" in args:
        i = args.index("-o") + 1
        args[i] = str(Path(args[i]).resolve())
    elif args[0] == "build":
        raise SystemExit("Specify an output file using -o PATH")

    def go(*command, cwd=ROOT, capture=False):
        return subprocess.run(["go", *command], cwd=cwd, check=True,
                              stdout=subprocess.PIPE if capture else None, text=True)

    pinned = json.loads(go("list", "-m", "-json", MODULE, capture=True).stdout)
    if pinned["Version"] != VERSION or pinned.get("Replace"):
        raise SystemExit("Unexpected ipatool module version or replacement")
    cached = json.loads(go("mod", "download", "-json", f"{MODULE}@{VERSION}", capture=True).stdout)
    if cached["Sum"] != SUM:
        raise SystemExit("Unexpected ipatool module checksum")
    go("mod", "verify")

    # Go forbids overlays inside GOMODCACHE. Extend a private verified copy.
    # Relative replacement keeps machine-specific paths out of build metadata.
    with tempfile.TemporaryDirectory(prefix="returny-build-") as temp:
        stage = Path(temp)
        for src in [ROOT / "go.mod", ROOT / "go.sum", ROOT / "catalog.json", *ROOT.glob("*.go")]:
            shutil.copyfile(src, stage / src.name)
        upstream = stage / "upstream"
        shutil.copytree(cached["Dir"], upstream)
        for source, target in BRIDGES.items():
            dest = upstream / target
            if dest.exists():
                raise SystemExit(f"Upstream already contains bridge {target}")
            dest.parent.chmod(0o755)
            shutil.copyfile(ROOT / "bridge" / source, dest)
        patch_source(upstream / "internal/sap/unicorn/cache_runtime.go", {
            "goos := runtime.GOOS": """if runtime.GOOS == "darwin" {
		if library, err := returnyBundledLibrary(); err != nil || library != "" {
			return runtimePaths{library: library}, err
		}
	}
	goos := runtime.GOOS""",
        })
        prepare_login(upstream)
        prepare_download(upstream)
        prepare_history(upstream)
        go("mod", "edit", f"-replace={MODULE}@{VERSION}=./upstream", cwd=stage)
        go(args[0], "-mod=readonly", *args[1:], cwd=stage)
        if args[0] == "test":
            flags = ["-race"] if "-race" in args else []
            # Other upstream tests require generated mocks outside the module zip.
            store = upstream / "pkg/appstore"
            files = json.loads(go("list", "-json", ".", cwd=store, capture=True).stdout)["GoFiles"]
            go("test", "-mod=readonly", *flags, "-count=1", *files,
               "returny_install_download_test.go", "returny_history_test.go", "returny_login_test.go", cwd=store)
            transport = upstream / "internal/store/emulator"
            files = json.loads(go("list", "-json", ".", cwd=transport, capture=True).stdout)["GoFiles"]
            go("test", "-mod=readonly", *flags, "-count=1", *files,
               "returny_transfer_url_test.go", cwd=transport)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from None
