pragma Singleton
import QtQuick

// Every colour, size and font. The other files hold no raw colours.
QtObject {
    readonly property bool dark: Application.styleHints.colorScheme === Qt.ColorScheme.Dark

    // surfaces
    readonly property color back: dark ? "#0b0b0d" : "#ffffff"
    readonly property color side: back
    readonly property color raised: dark ? "#18181c" : "#f1f1f3"
    readonly property color hover: fill
    readonly property color fill: dark ? "#26262c" : "#e6e6ea"      // buttons, on any surface
    readonly property color fillHover: line
    readonly property color line: dark ? "#34343c" : "#d4d4da"
    // text
    readonly property color text: dark ? "#f2f1ee" : "#111114"
    readonly property color soft: dark ? "#a5a4ab" : "#5a5a64"
    readonly property color bad: dark ? "#ff9d8f" : "#b3261e"
    // actions: sherbet lemon, always with dark text on it
    readonly property color main: "#ffd34e"
    readonly property color mainHover: "#ffe07d"
    readonly property color mainInk: "#2b2203"
    readonly property color mainLine: dark ? "#ffd34e" : "#8a6500"   // lines and focus rings

    // over a video or picture, the same in both themes
    readonly property color glass: "#d90b0b0d"
    readonly property color shade: "#cc0b0b0d"     // behind a time or a count
    readonly property color glassHover: "#33ffffff"
    readonly property color glassInk: "#ffffff"
    readonly property color glassSoft: "#ccffffff"

    // sizes
    readonly property int xs: 4
    readonly property int s: 8
    readonly property int m: 12
    readonly property int l: 16
    readonly property int xl: 24
    readonly property int xxl: 40
    readonly property int control: 34
    readonly property int round: 2
    readonly property int bar: 4
    readonly property int gap: 2

    // type
    readonly property string body: "Segoe UI Variable Text"
    readonly property string head: "Bahnschrift"     // headings, counts and times
    readonly property string icons: "Segoe Fluent Icons"
    readonly property int small: 12
    readonly property int normal: 14
    readonly property int big: 17
    readonly property int title: 34
    readonly property int code: 44
    readonly property int large: 22

    readonly property int quick: calm ? 0 : 130
    readonly property int slow: calm ? 0 : 220

    // headings: condensed capitals. Greek capitals carry no accents.
    function display(size) { return Qt.font({ family: head, pixelSize: size, letterSpacing: size * 0.02, variableAxes: { wdth: 75 } }) }
    function caps(words) { return String(words).normalize("NFD").replace(/([\u0370-\u03ff]\u0308?)\u0301/g, "$1").normalize("NFC").toUpperCase() }

    function clock(seconds) {
        const whole = Math.max(0, Math.round(seconds || 0)), h = Math.floor(whole / 3600), m = Math.floor(whole / 60) % 60
        const two = (n) => String(n).padStart(2, "0")
        return h ? `${h}:${two(m)}:${two(whole % 60)}` : `${m}:${two(whole % 60)}`
    }
    function when(seconds) {
        if (!seconds) return ""
        const then = new Date(seconds * 1000), now = new Date()
        const time = Qt.formatTime(then, "hh:mm")
        if (then.toDateString() === now.toDateString()) return `today at ${time}`
        const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        return `${then.getDate()} ${months[then.getMonth()]} ${then.getFullYear()} at ${time}`
    }
    function megabytes(bytes) {
        return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(0.1, (bytes || 0) / 1e6).toFixed(1)} MB`
    }
}
