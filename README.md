# DeepSeek V4.1 Flash on your own Colab, inside LM Studio Bionic

One double-click starts an uncensored build of DeepSeek V4.1 Flash on a Google Colab machine (paid from **your own** Colab compute units), loads it with [Strata](https://github.com/Niko1221/Strata), and makes it available on your PC at `http://127.0.0.1:18123/v1`. It also adds the model to LM Studio Bionic. A local dashboard (English and Dutch) shows progress, tokens per second, time left and your remaining units.

> **Status:** new. Tried in one night (23-24 December 2026), on a handful of questions. A100 80 GB: 7 to 24 tokens per second. With the model's lookup table on the machine's local SSD, a 14,000-token message (what LM Studio Bionic sends with a first question) takes about 17 seconds to read instead of 141, and a follow-up about 1 second. That was measured after moving the table by hand; the starter now downloads straight to that SSD, but a complete start that way has not been tried yet. A100 40 GB: 1 to 4 tokens per second, too slow. Check the code it writes: one of the small coding answers contained a bug.
>
> Unofficial hobby project, not affiliated with Google, DeepSeek, LM Studio, Strata or AtomicChat.

## What you need

- Windows 10/11 with [Python 3.12+](https://www.python.org/downloads/)
- A Google account with Colab compute units (Google AI Pro, Colab Pro or pay-as-you-go). Open [Colab](https://colab.research.google.com/) once in your browser first and accept its terms.
- Optional: LM Studio Bionic, with *external API models* switched on

## Start

1. Download this repo (**Code > Download ZIP**) and unzip it to a short path such as `C:\DeepSeek`.
2. Double-click **`Start DeepSeek.cmd`**. The dashboard opens in your browser.
3. Choose after how many hours it should stop by itself and click **Start DeepSeek**.
4. First time only: a Google page opens. Pick the account that has Colab units, tick **Colaboratory**, click **Copy**. The starter reads that code from your clipboard, so there is nothing to paste.
5. Colab opens in your browser. Click **Connect** at the top right and leave that tab open; the starter takes the machine over.
6. Wait until the dashboard says **DeepSeek is ready**, then pick **DeepSeek V4.1 Flash (Colab)** in Bionic.

Keep the black window open while you chat. Click **Stop the machine** when you are done, or close the black window: both shut the machine down and stop the costs. Closing only the browser tab does not.

## Good to know

| | |
|---|---|
| Machine | The connect page asks for an A100 with high RAM, but Google may give the smaller 40 GB one without saying so. That one is too slow, so the starter gives it back and asks you to click **Connect** again; change it under **Runtime > Change runtime type** if you like (G4 also fits). **Keep trying automatically** skips the website and asks for a G4, A100 (80 GB) and H100 in turn for up to an hour. On our test evening that route kept answering "full" while the website did give an A100. |
| Cost | A100 80 GB: about 13 units per hour (seen December 2026). Other machines have other rates, and the H100 rate is not known yet. The dashboard shows the rate once the machine is on. |
| Start-up | The model (about 240 GB) is downloaded and loaded again on every start, because Colab wipes the machine when it stops. |
| Privacy | Your prompts go to your own Colab machine over an SSH connection made by Google's official [Colab CLI](https://github.com/googlecolab/google-colab-cli). The model port is not public. |
| Safety | If your PC crashes or loses its connection, the machine may keep running and cost units. Check **Runtime > Manage sessions** in Colab. |

The model has its refusals removed and can give wrong or harmful answers. You are responsible for how you use it. Follow the [Colab terms](https://colab.research.google.com/pro/terms/v1) and use one account of your own.

## What is stored on your PC

- `%USERPROFILE%\.deepseek-colab`: the Colab CLI and an SSH key used only for this
- Your Google sign-in, in Windows Credential Manager (sign out with `%USERPROFILE%\.deepseek-colab\venv\Scripts\colab.exe logout`)
- One extra entry in Bionic's `external-api-models.json` (a backup is made first)

Never share `.deepseek-colab` or the sign-in code.

## Files

| File | Runs on | Does |
|---|---|---|
| `Start DeepSeek.cmd` | PC | Installs once, then starts everything |
| `app/dashboard.py` | PC | Creates the machine, keeps the connection, stops the machine, serves the dashboard |
| `app/page.html` | PC | The dashboard page |
| `app/signin.py` | PC | Google sign-in |
| `app/adopt.py` | PC | Takes over the machine you connected on the Colab website |
| `connect.ipynb` | Colab website | Page with the right machine type, only used to click Connect |
| `app/bionic.py` | PC | Adds the model to Bionic |
| `app/remote.py` | Colab | Downloads and loads the model |

The dashboard is only reachable from your own PC (`http://127.0.0.1:18100`).

To use another model, change the downloads and names in `app/remote.py` and `app/bionic.py`.
