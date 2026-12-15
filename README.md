# PyMOL AI-Assistant standalone package

**Version 0.8.0** bundles free, open-source PyMOL 3.1.0 with a publication figure workspace and an optional AI assistant. You can open structures, compare panels and export figures offline. The installers set up a normal desktop app without a separate Python or Conda installation.

## Download installers

| Platform | Version 0.8.0 download |
| --- | --- |
| Mac — Apple Silicon (M-series) | [Download arm64 DMG](https://github.com/AlvinAi-cloud/PyMOL-AI-Assistant/releases/download/v0.8.0/PyMOL-AI-Assistant-0.8.0-macOS-arm64.dmg) |
| Mac — Intel | [Download x86_64 DMG](https://github.com/AlvinAi-cloud/PyMOL-AI-Assistant/releases/download/v0.8.0/PyMOL-AI-Assistant-0.8.0-macOS-x86_64.dmg) |
| Windows — x64 | [Download Setup EXE](https://github.com/AlvinAi-cloud/PyMOL-AI-Assistant/releases/download/v0.8.0/PyMOL-AI-Assistant-0.8.0-Windows-x64-Setup.exe) |
| Ubuntu — amd64 (built on 22.04) | [Download DEB](https://github.com/AlvinAi-cloud/PyMOL-AI-Assistant/releases/download/v0.8.0/PyMOL-AI-Assistant-0.8.0-Ubuntu-amd64.deb) |

[All release files and source](https://github.com/AlvinAi-cloud/PyMOL-AI-Assistant/releases/tag/v0.8.0) · [SHA-256 checksums](https://github.com/AlvinAi-cloud/PyMOL-AI-Assistant/releases/download/v0.8.0/SHA256SUMS-0.8.0.txt)

To update, choose **Help → Check for Update…** or **AI Assistant → Check for Update…**. Download the installer for your platform, save your work and quit PyMOL before installing. The app contacts GitHub only when you request an update check. No AI account is required.

The Mac apps have ad hoc signatures and have not been notarized by Apple. The Windows installer is unsigned. Your operating system may show a warning. On an M-series Mac, choose the arm64 package for native execution.

## Publication Figures

![The Publication Figures workspace showing matched cartoon, surface and ligand focus panels in PyMOL](artwork/readme/publication-figures.png)

*Soft lighting on a molecular surface. Each thumbnail uses the same camera, structure and chain colors.*

1. Choose **Example**, then **Figures…** in the assistant dock. The same workspace is available under **Presets → Publication Figures…**.
2. Choose Cartoon, Surface, Focus or Current view. All panels use one camera and molecular state. For Focus, leave Highlights blank for organic ligands and actively selected protein residues, or enter a selection such as `sele`. Adjust protein transparency and keep or hide existing labels.
3. Choose any of the eight lighting presets or keep the current lighting. Select a background, projection, quality and dimensions. Use **Lighting and edges** to adjust individual settings.
4. Click **Preview** to inspect a small Ray rendering of each panel. Choose a thumbnail to enlarge it. Preview and export run in a separate PyMOL instance. **Apply view** changes the live scene and saves a checkpoint.
5. Choose **Export set…** for 300 dpi PNGs in a fresh folder, plus **figure.json** and a display command record per panel. Choose 256–4800 pixels per dimension, up to 12 megapixels per panel. **Folder…** sets the default location for assistant exports, initially Pictures/PyMOL Figures.

Use **Save as…** to reuse settings on another structure. To repeat an export later, open the original session, choose **Load recipe…** and select **figure.json**. The recipe contains display choices, framing, state, sizes and output hashes. Your source session supplies the molecules, selections, labels, colors and other scene settings. Exact pixels can vary between Ray runs. **Include full source session** saves all objects in `source.pse`, including hidden ones. Leave it off for figures you plan to share unless you also intend to share the data.

### Reference matching

Connect a vision model and choose **Attach** or paste an image. Use **Match reference…** in the figure workspace to start a request from its current settings. For example, ask “Match the lighting in this reference. Preview a cartoon, surface and translucent ligand view. Keep my camera and colors.” The model can compare labeled previews and adjust settings before export. PyMOL renders the loaded coordinates. Figures also work offline.

Choose **Test capabilities** to check text, native structured actions where available, and image input. The tests send up to three small, synthetic requests. Provider charges may apply. OpenAI and eligible ChatGPT connections can use structured actions. Compatible endpoints can enable them through the capability test. The app validates all actions locally and supports a portable JSON format for other providers.

## Graphics presets

Choose Simple, Soft, Full, Flat, Publication, Illustration, Paper Cutout or Studio. Use the **Presets** menu or the shortcut below Builder/Properties/Rebuild. The AI assistant can apply the same presets and options.

![PyMOL AI-Assistant window showing the Presets shortcut, molecular viewport, and docked assistant](artwork/readme/application-ui.jpg)

*The bundled example in the desktop app with Paper Cutout lighting and Pastel chains.*

Choose a lighting preset, then adjust shadows, silhouettes, background, material, depth cueing, surface shading, outlines, projection, or render quality. Optional polymer palettes color chains or show residue order. The lighting presets preserve the camera, representations, and molecular colors. **Publication** selects a white background. Choose a preset first and adjust the background afterward for transparent PNG export.

![Eight PyMOL lighting presets on the same structure and camera view](artwork/readme/lighting-presets.png)

*Ray renders of all eight lighting presets using the same camera, colors, and cartoon representation.*

### Surface and ligand examples

![Soft, Paper Cutout, and Studio lighting on a molecular surface with a ligand](artwork/readme/surface-lighting.png)

*Soft emphasizes crevices, Paper Cutout adds contours, and Studio brings out highlights on the same molecular surface.*

![Original cartoon, transparent protein with opaque ligand, and ligand plus selected residues](artwork/readme/ligand-focus.png)

**Transparent protein + highlights** makes the protein 70% transparent and shows ligands and selected residues as opaque sticks. Try it with Soft lighting to see contacts inside the protein.

Choose **Ray** in **Draw/Ray** or select **Render preview (Ray)** to see shadows and outlines. **Presets → Help** explains options, combinations, and export. **AI Assistant → Help** covers setup, example requests, native commands, and scene recovery.

## Use

- On **macOS**, open the DMG for your processor, drag **PyMOL AI-Assistant.app** into Applications, and launch that copy.
- On **Windows x64**, run **Setup.exe** and launch **PyMOL AI-Assistant** from the Start menu. The installer runs per user and offers a desktop shortcut.
- On **Ubuntu amd64**, install the DEB with `sudo apt install ./PyMOL-AI-Assistant-0.8.0-Ubuntu-amd64.deb`, then launch it from the applications menu.

The apps need native graphics drivers with OpenGL 2.1 or newer and the usual desktop OS libraries. The Windows test environment uses a software driver that is excluded from the installer.

On first launch, choose which document types should open here by default. Supported formats include PDB (`.pdb`), mmCIF (`.cif`, `.mmcif`), PyMOL sessions (`.pse`), Mol/SDF (`.mol`, `.sdf`) and Mol2 (`.mol2`). On macOS and Ubuntu, only checked types change. Windows registers the checked formats and opens Settings for the user to confirm the preferred app. Choose Skip to keep existing preferences. Reopen this setup through **AI Assistant → File Types…**. PyMOL-based app and format-labeled document icons are bundled. Finder may need a moment to refresh cached icons after a preference changes. File association setup is per user and requires no administrator password.

Use **File → Open** to load a structure or session. For a single image, use PyMOL’s **Draw/Ray** and **Export image as** controls. Use **Figures…** for matching panels and repeatable exports.

## AI controls and privacy

Open **AI Assistant → Accounts and Models…** and choose or enter an accessible model ID. Options include the OpenAI API, Anthropic, Gemini, compatible or local APIs, and browser sign-in for eligible ChatGPT accounts. API access and costs depend on the provider. No credentials are imported from other apps. Automated tests use a simulated provider and do not verify live account access or model quality.

**Send** starts one task of up to eight steps. The final step is reserved for reporting results. Each request contains your current instruction, recent chat and a scene summary with object names, chain names, visibility, representations, selections, state and camera. The assistant can request the current viewport, the application window or FASTA for a selection. A window image can include the console and conversation. Extracted sequences reflect loaded atoms and may omit unresolved residues. Requested molecular output, file paths and images go to the configured provider. Attached references can accompany multiple visual comparisons in one task. Text-only models can use molecular queries.

**Chats** starts or reopens a conversation for this project and connection. Switching projects or providers separates chat and clears attachments. Use **New project with this scene** for an explicit boundary. Saved local chats contain your messages and the assistant’s replies, which may quote private information. Raw tool records and images stay out of the chat archive. **Clear** removes the current chat and draft. **Local chat archive…** lets you read and delete earlier conversations without sending them to the provider.

Supported PyMOL commands run automatically. The assistant can create selections and objects, change representations and colors, measure distances, align structures, and load and save files. The activity panel shows commands, output and errors. Arbitrary Python, shell scripts, aliases and command callbacks are outside the assistant’s tool set. Check results before using them in a figure or drawing scientific conclusions.

Before a changing turn, the app saves a recovery checkpoint. All command rounds within the turn share that checkpoint. Ask the assistant to undo or restore the last edit to this project. Read-only queries leave the checkpoint intact. To recover another project or an earlier session after a restart, choose **Chats → Recover earlier scene…**. The app backs up the current scene before restoring and keeps up to three edit checkpoints per project and 18 recovery files in total. These files contain molecular data. Recovery cannot reverse saved-file overwrites, downloads or other external effects. Cancellation takes effect after the active command or Ray panel completes.

The assistant opens in a narrow, resizable dock. Use **AI Assistant** in the menu bar to show it again after closing it.

Preferences, logs, chat text, custom presets and recovery files are local to your profile.

| Platform | Profile directory |
| --- | --- |
| macOS | `~/Library/Application Support/PyMOL AI-Assistant` |
| Windows | `%LOCALAPPDATA%/PyMOL AI-Assistant` |
| Linux | `$XDG_CONFIG_HOME/pymol-ai-assistant` or `~/.config/pymol-ai-assistant` |

On macOS the app stores remembered credentials and sign-in tokens in Keychain. The Mac app moves a previously saved credential from its own profile to Keychain when reading it. Windows and Linux builds use local credential files.

The app ignores other PyMOL startup scripts/plugins at launch. Its standard PyMOL menus remain available for molecular workflows. The native workflow gates installer creation on frozen GUI, Draw/Ray, graphics menu/tooltip and AI integration checks. Windows and Ubuntu installer jobs also install the package and exercise the installed Draw/Ray popup.

## Source and build

This is an independent distribution. PyMOL is a trademark of Schrödinger, LLC. The build compiles unmodified [official Open-Source PyMOL 3.1.0](https://github.com/schrodinger/pymol-open-source/tree/f51e58f6b08308c41c85b9d12a23231f49ca325a) from a pinned source archive. Fast MMTF/msgpack-c support is disabled. VMD molfile plugins and COLLADA support retain their upstream defaults.

`scripts/build_native.py` builds each native platform. `scripts/build_macos.py` retains the original Intel Mac build pipeline. `setup.py` freezes Python/PyMOL/Qt and bundles the independently built AI helper. The source of that helper is in `ai-helper/` with a locked Cargo dependency graph. The Python adapter/panel is in `pymol_ai_assistant/`.

Application integration and the RDataCraft-derived helper are GPL-3.0-or-later. PlasmidCraft contributions retain their MIT notice. Open-Source PyMOL and all bundled dependencies retain their own licenses. See `LICENSE` and `licenses/`.

The assistant is a molecular visualization aid. It does not validate biological conclusions or replace inspection of structures and calculated results.

Vision transport formats follow the official [OpenAI](https://developers.openai.com/api/docs/guides/images-vision), [Anthropic](https://platform.claude.com/docs/en/build-with-claude/vision), and [Gemini](https://ai.google.dev/gemini-api/docs/image-understanding) documentation. Offline tests check request contents.

The GUI tests open the native Draw/Ray popup, exercise both render buttons and check the output. They also test matching figure exports with a synthetic reference image and confirm that the source scene stays unchanged.

## Native platform installers

See [CONTRIBUTING.md](CONTRIBUTING.md) and [.github/workflows/installers.yml](.github/workflows/installers.yml). Outputs are native Apple Silicon and Intel Mac DMGs, a Windows x64 Setup EXE, and an Ubuntu amd64 DEB. Successful native jobs upload installers as GitHub Actions artifacts. No installer is represented as complete until its native GUI checks pass.
