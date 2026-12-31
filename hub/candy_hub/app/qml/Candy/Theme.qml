pragma Singleton
import QtQuick

// Every colour, size and font. The other files hold no raw colours.
QtObject {
    readonly property bool dark: Application.styleHints.colorScheme === Qt.ColorScheme.Dark

    // surfaces
    readonly property color back: dark ? "#25232d" : "#f6f5f9"
    readonly property color side: dark ? "#1c1a23" : "#e9e6f0"
    readonly property color raised: dark ? "#34313f" : "#ffffff"
    readonly property color hover: dark ? "#3f3b4c" : "#dcd8e6"
    readonly property color fill: dark ? "#474357" : "#e4e0ed"      // buttons, on any surface
    readonly property color fillHover: dark ? "#56516a" : "#d3cde0"
    readonly property color line: dark ? "#454154" : "#cfc9dc"
    // text
    readonly property color text: dark ? "#f5f2fa" : "#211e2b"
    readonly property color soft: dark ? "#b3adc2" : "#5d576d"
    readonly property color bad: dark ? "#ff9d8f" : "#b3261e"
    // actions: sherbet lemon, always with dark text on it
    readonly property color main: "#ffd34e"
    readonly property color mainHover: "#ffe07d"
    readonly property color mainInk: "#2b2203"
    readonly property color mainLine: dark ? "#ffd34e" : "#8a6500"   // lines and focus rings

    // over a video or picture, the same in both themes
    readonly property color glass: "#b81c1a23"
    readonly property color glassHover: "#33ffffff"
    readonly property color glassInk: "#ffffff"
    readonly property color glassSoft: "#ccffffff"

    // one candy per collection
    readonly property var candies: ["#ff7aa8", "#5fd6b4", "#6bb8ff", "#ff9b54", "#b99bff", "#b7dc5a", "#ff7464", "#58cfe0"]
    function candy(collectionId) { return candies[(collectionId - 1 + candies.length) % candies.length] }

    // sizes
    readonly property int xs: 4
    readonly property int s: 8
    readonly property int m: 12
    readonly property int l: 16
    readonly property int xl: 24
    readonly property int xxl: 40
    readonly property int control: 36
    readonly property int round: 10

    // type
    readonly property string body: "Segoe UI Variable Text"
    readonly property string head: "Bahnschrift"     // headings, counts and times
    readonly property string icons: "Segoe Fluent Icons"
    readonly property int small: 12
    readonly property int normal: 14
    readonly property int big: 17
    readonly property int title: 28

    readonly property int quick: calm ? 0 : 130
    readonly property int slow: calm ? 0 : 220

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
