# haushalt

A small tool for macOS that reminds a household of maintenance jobs, inspection dates and
cancellation deadlines. Its page and its reminders are in German.

## Using it

### Before the first start

The tool needs Python 3.14 and Apple's command line tools (they build the small program that
writes the reminders). It needs no account and costs nothing. Reminders reach your iPhone when
iCloud is switched on for Reminders and for iCloud Drive on both devices.

The folder of the program is assumed to be `p-4244` in your home folder. If it lies elsewhere,
use that place instead.

### Starting it

With the mouse:

1. Open the **Finder**.
2. In the menu bar choose **Go** (*Gehe zu*), then **Home** (*Benutzerordner*).
3. Double-click the folder **p-4244**.
4. Double-click **start.command**. A window with text opens.
5. If your Mac asks for access to Reminders (*Erinnerungen*), allow it. It may ask more than once,
   and may name Terminal or Python.
6. When the window says „Das Werkzeug läuft“, close it.
7. Double-click **Was ansteht** in the same folder. Your browser shows the page. You can drag
   this file to the Desktop or the Dock.

In the Terminal: press **⌘ Space**, type `Terminal`, press Return, then type this and press Return:

```sh
cd ~/p-4244 && python3.14 install.py
```

Your own data is what you type into the page; there is nothing else to set up. From now on the
tool starts by itself when you log in.

If the start says that the port is taken, another program uses the same number. Start it in the
Terminal with another one: `cd ~/p-4244 && python3.14 install.py --port 8650`.

### Ending it

Closing the browser does not end the tool; it keeps reminding.

With the mouse: in the Finder open the folder **p-4244** as above and double-click
**stop.command**.

In the Terminal:

```sh
cd ~/p-4244 && python3.14 install.py --stop
```

Your data stays. Reminders already written stay in Apple Reminders. Start it again as above.

### From day to day

- **Add:** open the page and click **Ersten Eintrag anlegen** or **Neuer Eintrag**. Choose the
  kind (*Art*): maintenance (*Wartung*), inspection (*Prüfung*) or cancellation (*Kündigung*).
  For a contract you give its end, the notice period and the renewal; the page shows the last
  day to cancel before you save. Click **Speichern**.
- **Look:** the page shows the year. Yellow is due within 14 days, red is overdue.
- **Tick off:** tick the reminder on your iPhone or Mac in the list **Haushalt**, or click the entry
  on the page and then **Abhaken**. The next date follows. For a contract, ticking means: decided
  for this term.
- **Change or delete:** click the entry, then **Speichern** or **Löschen**.
- **A contract you have cancelled:** click it, then **Gekündigt**.
- Deleting and cancelling ask once before they act. So does the page before it drops something you
  typed and did not save.
- Once a month a reminder tells you that the tool runs and what is due next. If it stays away,
  start the tool again.
- A line in a red frame at the top of the page says what does not work, for example that access to
  Reminders is missing.

While the Mac is off or asleep, a reminder does not ring again; it stays on the iPhone as overdue.
What you tick on the iPhone meanwhile is taken over when the Mac runs again.

The dates are calendar arithmetic, not legal advice. Check your contract.

### Where things lie

| What | Where | On GitHub |
|---|---|---|
| The program | the folder `p-4244` | yes, and that repository is public |
| Your data | `~/Library/Application Support/haushalt/data.json` | no |
| The copy of your data | iCloud Drive, folder `haushalt` | no |

The copy is made after every change. To see the data folder, choose **Go** in the Finder, hold
**⌥**, and click **Library**, then **Application Support**, **haushalt**. It also holds `log.txt`,
where the tool notes what went wrong.

### A new Mac, or a lost data file

The tool never overwrites a copy in iCloud Drive that it did not write from this Mac.

- **Nothing entered here yet:** the page says the data file cannot be read
  (*Die Datendatei kann nicht gelesen werden*). Take the copy over as below.
- **You had already entered something,** for example because iCloud Drive had not delivered the old
  copy yet: the page says that there is a `data.json` which does not come from here (*die nicht von
  hier stammt*). Nothing is copied until you choose which of the two counts.

**To take over the copy** (what you entered on this Mac is then gone):

1. End the tool (**stop.command**).
2. In the Finder, open **iCloud Drive**, then the folder **haushalt**.
3. Open a second window (**⌘ N**), choose **Go** in the menu bar, hold **⌥**, click **Library**,
   then open **Application Support**, then **haushalt**.
4. Hold **⌥** and drag `data.json` from the first window into the second, then choose **Replace**
   (*Ersetzen*). Holding **⌥** copies the file instead of moving it.
5. Start the tool (**start.command**).

A new Mac may make its own list **Haushalt** in Reminders. If you then see two, delete the old one.

**To keep what is on this Mac:** in iCloud Drive, folder **haushalt**, rename `data.json` to
`data-old.json`. Within five minutes the tool writes its own copy, and the old entries stay in the
renamed file.

If you move the folder of the program, start it again from the new place.

### Changing the program

A change begins in this folder with `/devloop:start-work` in Claude Code, which asks you what it
is to be. After a change, start the tool again so that it runs the new program.
