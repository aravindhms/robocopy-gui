# Robocopy Desktop GUI

A modern, standalone Windows desktop application wrapping Microsoft's native **Robocopy** (Robust File Copy) utility in a sleek, dark-themed graphical user interface. 

Built using Python 3 and **CustomTkinter**, this application runs fully locally as a native desktop window without requiring a local web server or internet connection.

---

## Features

- **Native Directory Selectors**: Easily select Source and Destination paths using Windows folder explorer dialogs.
- **Path Swapping**: A quick **⇄ Swap Paths** action to reverse source and destination paths.
- **Tabbed Option Builder**:
  - **Copy Options**: Standard mirror (`/MIR`), subdirectory copies (`/S` / `/E`), purge operations (`/PURGE`), and restartable or backup execution modes (`/Z` / `/B`).
  - **Filters**: Exclude specific files (`/XF`), folders (`/XD`), file size boundaries (`/MAX` / `/MIN`), and age exclusions (`/XO` / `/XN`).
  - **Performance & Logs**: Multi-threaded execution thread limits (`/MT`), retries & wait time controls (`/R` / `/W`), listing options (`/L` dry run), and log outputs (`/NFL` / `/NDL` / `/TEE`).
- **Live Command-Line Preview**: Generates the exact `robocopy` syntax in real-time as checkboxes and input fields are toggled.
- **Asynchronous Execution Threading**: Launches copying in a background worker, preventing the UI from freezing. Includes safety process tree termination when **■ Stop Copy** is clicked.
- **Real-Time Terminal Console**: Streams copy logs live with color-coded syntax highlighting (blue for folders, green for success, red for errors, yellow for warnings).
- **Log Sanitation**: Filters out noisy percentage progress indicators from the terminal to keep logs clean, using them instead to drive the graphical progress bar.
- **Job History Panel**: Keeps a local database (`jobs_history.json`) of past runs. Double-clicking any historical card immediately restores its directories and parameters back into the UI and loads its full text log.

---

## Installation & Setup

Ensure you have **Python 3** installed on your system.

1. Clone or download this repository.
2. Double-click the **`run.bat`** file.
   - The launcher script will check if dependencies are installed, install `customtkinter` if missing, and launch the application seamlessly.

Alternatively, you can install the packages and run the app manually:
```bash
pip install -r requirements.txt
pythonw main.py
```

---

## Project Structure

- `main.py`: Core GUI implementation, multithreaded process runner, history controller, and exit status decoder.
- `requirements.txt`: Python package dependencies.
- `run.bat`: Launcher batch script.
- `jobs_history.json`: Database storing parameters of past executions.
- `logs/`: Directory storing raw log files for completed copy jobs.

---

## Robocopy Exit Codes

The application includes an integrated exit status decoder that translates Robocopy's bit-mask codes:
- **Code 0**: Success (Directories match, no files copied).
- **Code 1**: Files copied successfully.
- **Code 2**: Extra files detected in destination directory (No errors).
- **Code 4**: Mismatched files/folders detected (Warning).
- **Code 8**: Several files could not be copied (Warning/Error).
- **Code 16**: Serious error occurred (Failed).
