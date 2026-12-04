xemu-dev_pgraph_test_results
===

** WARNING: YOU PROBABLY WANT [xemu-nxdk_pgraph_tests_results](https://github.com/abaire/xemu-nxdk_pgraph_tests_results) rather than this repo **

This repo is solely intended to showcase test results for pull requests of [xemu](http://xemu.app).

[Results are browsable on this repo's Pages page](https://abaire.github.io/xemu-dev_pgraph_test_results)

## Usage for xemu contributors

If you are doing xemu development:

### One time setup
1. Create a new instance of this template repository (click the "Use this template" button)
2. Edit the README.md file and update the "Results are browsable..." links just above to point at your repo instead of the template repo (generally just change `abaire` to your username).
3. Ensure you have Python 3.12 or newer installed. (The run scripts will automatically set up a virtual environment and install dependencies on first execution.)
4. Go through the below steps for the first PR. The "Deploy site" step will fail with something like `not allowed to deploy to github-pages due to environment protection rules.`
5. Go to the `Settings` for your repository and change the `Pages` "Build and deployment" setting to `GitHub Actions`.
6. Go to `Settings` `Environments` and edit the `github-pages` environment. Change `Deployment branches and tags` from `Selected branches and tags` to `No restriction`.
7. Go back to the failed action via `Actions` in the top bar and "Re-run failed jobs".

### For each xemu PR
1. Create a new branch in your repository, ideally matching the branch name of your xemu work, for clarity.
2. Use `./user_scripts/run.sh` (macOS/Linux) or `user_scripts\run.bat` (Windows) to run the [nxdk_pgraph_tests](https://github.com/abaire/nxdk_pgraph_tests) against your development xemu build. If running on a reasonably powerful machine you may wish to use the `-S` parameter to parallelize execution. See `./user_scripts/run.sh --help` (or `user_scripts\run.bat --help`).
3. Examine the results and commit them to your new branch if they look correct. For readability, you may want to reference a xemu issue in your commit name; e.g., "Results of fix for xemu#1234".
4. Push the new results branch to your repository and create a PR. The associated GitHub action will compare the results to [hardware golden results](https://github.com/abaire/nxdk_pgraph_tests_golden_results) and the best known [xemu results](https://github.com/abaire/xemu-nxdk_pgraph_tests_results). Then will add the diffs to the GitHub Pages page for your repo as a new page matching the branch name.

You can then add a link to that results page to your xemu PR.

[This generate_xemu_dev_pgraph_test_results_branch.sh script](https://github.com/abaire/xemu-util-scripts/blob/5c676ac2f1cfd7cb9420cb815919f8875fda067c/generate_xemu_dev_pgraph_test_results_branch.sh) automates some of this work and may be cloned or extended to support different workspace layouts.

During active development, it may be useful to filter the set of tests being run to those expected to change. See `./user_scripts/run.sh --help` for details.

### Choosing the xemu baseline

By default, the build workflow automatically picks the [xemu results](https://github.com/abaire/xemu-nxdk_pgraph_tests_results) archive closest to (but not newer than) the xemu version of your results. It prefers a matching platform/renderer, then the newest version, where a pre-release build such as `xemu-0.8.139-33-g04ff7fb4a7-...` beats `xemu-0.8.139-27-g...` and the bare `0.8.139` release.

If your xemu work is based on a specific version, you can pin the baseline instead. Paste either the version id or the results site URL for that version:

- **Locally generated results**: create `results/xemu_baseline.txt` in your results branch with one line, e.g. `xemu-0.8.139-33-g04ff7fb4a7-04ff7fb4a750496e311498550bfb8ce5f54b7534` or `https://xemu-project.github.io/xemu-nxdk_pgraph_tests_results/#xemu-0.8.139-33-g04ff7fb4a7-04ff7fb4a750496e311498550bfb8ce5f54b7534`. Lines starting with `#` are ignored.
- **Run PGraph Tests for xemu PR workflow**: set the `xemu_baseline` input. The value is checked before any tests run and is recorded as `results/xemu_baseline.txt` in the generated results PR.
- **Fixing an existing branch**: manually run the **Build** workflow from `main` with `target_branch` set to the existing results branch (e.g. `results/pr-3128-...`) and `xemu_baseline` set to the desired baseline (or leave `xemu_baseline` blank to re-run with the latest automatic scoring). Running from `main` ensures the latest workflow and scripts are used even if the results branch predates them. `xemu_baseline` takes precedence over `results/xemu_baseline.txt`.
