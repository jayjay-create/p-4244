// The only code that touches Apple Reminders. One request per start: JSON on standard input,
// one JSON answer on standard output. It has no bulk delete and removes no list, and before it
// changes or removes a reminder it checks that list and marker are the ones it was given.

import EventKit
import Foundation

typealias JSON = [String: Any]

struct Failure: Error {
    let code: String
}

let operations = ["request_access", "ensure_list", "fetch", "save", "remove"]

func text(_ request: JSON, _ name: String) throws -> String {
    guard let value = request[name] as? String else { throw Failure(code: "failed") }
    return value
}

func components(_ value: String) throws -> DateComponents {
    let numbers = value.split(whereSeparator: { "-T:".contains($0) }).compactMap { Int($0) }
    guard numbers.count == 5 else { throw Failure(code: "failed") }
    var result = DateComponents()
    result.calendar = Calendar(identifier: .gregorian)
    result.timeZone = TimeZone.current
    result.year = numbers[0]
    result.month = numbers[1]
    result.day = numbers[2]
    result.hour = numbers[3]
    result.minute = numbers[4]
    return result
}

func dueText(_ value: DateComponents?) -> Any {
    guard let due = value, let year = due.year, let month = due.month, let day = due.day else {
        return NSNull()
    }
    let date = String(format: "%04d-%02d-%02d", year, month, day)
    guard let hour = due.hour, let minute = due.minute else { return date }
    return date + String(format: "T%02d:%02d", hour, minute)
}

func completedText(_ reminder: EKReminder) -> Any {
    guard reminder.isCompleted else { return NSNull() }
    let format = DateFormatter()
    format.locale = Locale(identifier: "en_US_POSIX")
    format.dateFormat = "yyyy-MM-dd"
    return format.string(from: reminder.completionDate ?? Date())
}

// The marker is the URL, or else the last line of the notes.
func carries(_ reminder: EKReminder, _ marker: String) -> Bool {
    if let url = reminder.url?.absoluteString, !url.isEmpty {
        return url == marker
    }
    let notes = (reminder.notes ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    let last = notes.components(separatedBy: "\n").last ?? ""
    return last.trimmingCharacters(in: .whitespaces) == marker
}

func requestAccess(_ store: EKEventStore) throws {
    let answered = DispatchSemaphore(value: 0)
    var granted = false
    store.requestFullAccessToReminders { allowed, error in
        if let error = error {
            FileHandle.standardError.write(Data("\(error)\n".utf8))
        }
        granted = allowed
        answered.signal()
    }
    answered.wait()
    if !granted { throw Failure(code: "no_access") }
}

func list(_ store: EKEventStore, _ identifier: String) -> EKCalendar? {
    guard let found = store.calendar(withIdentifier: identifier),
        found.allowedEntityTypes.contains(.reminder)
    else { return nil }
    return found
}

// A list is never looked up by name: the one with this identifier, or a new one.
func ensureList(_ store: EKEventStore, _ request: JSON) throws -> String {
    if let identifier = request["list"] as? String, list(store, identifier) != nil {
        return identifier
    }
    let made = EKCalendar(for: .reminder, eventStore: store)
    made.title = try text(request, "title")
    // In iCloud, so that the list is on the iPhone too.
    let cloud = store.sources.first { $0.sourceType == .calDAV && $0.title == "iCloud" }
    let fallback = store.defaultCalendarForNewReminders()?.source
    guard let source = cloud ?? fallback else { throw Failure(code: "failed") }
    made.source = source
    try store.saveCalendar(made, commit: true)
    return made.calendarIdentifier
}

func fetch(_ store: EKEventStore, _ calendar: EKCalendar) throws -> [JSON] {
    let answered = DispatchSemaphore(value: 0)
    var found: [EKReminder]?
    store.fetchReminders(matching: store.predicateForReminders(in: [calendar])) { reminders in
        found = reminders
        answered.signal()
    }
    answered.wait()
    // No answer is not an empty list: the tool would make all its reminders again.
    guard let reminders = found else { throw Failure(code: "failed") }
    return reminders.map { reminder in
        [
            "item": reminder.calendarItemIdentifier,
            "title": reminder.title ?? "",
            "notes": reminder.notes ?? "",
            "url": reminder.url?.absoluteString ?? NSNull() as Any,
            "due": dueText(reminder.dueDateComponents),
            "completed": completedText(reminder),
        ]
    }
}

// The reminder a request names, only if it is in that list and carries that marker.
func own(_ store: EKEventStore, _ calendar: EKCalendar, _ request: JSON) throws -> EKReminder {
    let marker = try text(request, "marker")
    guard let item = store.calendarItem(withIdentifier: try text(request, "item")) as? EKReminder,
        item.calendar.calendarIdentifier == calendar.calendarIdentifier,
        carries(item, marker)
    else { throw Failure(code: "refused") }
    return item
}

func save(_ store: EKEventStore, _ calendar: EKCalendar, _ request: JSON) throws -> String {
    let reminder: EKReminder
    if request["item"] is String {
        reminder = try own(store, calendar, request)
    } else {
        reminder = EKReminder(eventStore: store)
        reminder.calendar = calendar
    }
    if request["completed"] as? Bool == true {
        reminder.isCompleted = true
    } else {
        let due = try components(try text(request, "due"))
        guard let moment = due.date else { throw Failure(code: "failed") }
        reminder.title = try text(request, "title")
        reminder.notes = try text(request, "notes")
        reminder.url = URL(string: try text(request, "marker"))
        reminder.dueDateComponents = due
        for alarm in reminder.alarms ?? [] {
            reminder.removeAlarm(alarm)
        }
        reminder.addAlarm(EKAlarm(absoluteDate: moment))
    }
    try store.save(reminder, commit: true)
    return reminder.calendarItemIdentifier
}

func answer(_ request: JSON) throws -> JSON {
    let operation = try text(request, "op")
    guard operations.contains(operation) else { throw Failure(code: "failed") }
    let store = EKEventStore()
    if operation == "request_access" {
        try requestAccess(store)
        return [:]
    }
    // Only request_access may bring up the prompt.
    guard EKEventStore.authorizationStatus(for: .reminder) == .fullAccess else {
        throw Failure(code: "no_access")
    }
    if operation == "ensure_list" {
        return ["list": try ensureList(store, request)]
    }
    guard let calendar = list(store, try text(request, "list")) else {
        throw Failure(code: "failed")
    }
    switch operation {
    case "fetch":
        return ["items": try fetch(store, calendar)]
    case "save":
        return ["item": try save(store, calendar, request)]
    default:
        try store.remove(try own(store, calendar, request), commit: true)
        return [:]
    }
}

var result: JSON
do {
    let input = FileHandle.standardInput.readDataToEndOfFile()
    guard let request = try JSONSerialization.jsonObject(with: input) as? JSON else {
        throw Failure(code: "failed")
    }
    result = try answer(request)
    result["ok"] = true
} catch let failure as Failure {
    result = ["ok": false, "error": failure.code]
} catch {
    FileHandle.standardError.write(Data("\(error)\n".utf8))
    result = ["ok": false, "error": "failed"]
}
if let output = try? JSONSerialization.data(withJSONObject: result) {
    FileHandle.standardOutput.write(output)
}
