import QtQuick
import QtQuick.Layouts

Rectangle {
    id: sidebar
    property string place
    property int collection
    signal chosen(string where, int which)
    readonly property var counts: hub.state.counts
    color: Theme.side

    ColumnLayout {
        anchors { fill: parent; margins: Theme.m }
        spacing: 2

        Row {
            spacing: Theme.s
            Layout.margins: Theme.s
            Layout.bottomMargin: Theme.l
            Image { source: "candy.svg"; sourceSize: Qt.size(60, 60); width: 30; height: 30; anchors.verticalCenter: parent.verticalCenter }
            Text { text: "Candy Snatcher"; font.family: Theme.head; font.pixelSize: 19; color: Theme.text; anchors.verticalCenter: parent.verticalCenter }
        }
        NavItem {
            Layout.fillWidth: true
            glyph: "\ue714"; text: "All videos"; count: sidebar.counts.done
            checked: sidebar.place === "library" && sidebar.collection === 0
            onClicked: sidebar.chosen("library", 0)
        }
        Label {
            visible: list.count > 0
            text: "Collections"; soft: true; font.pixelSize: Theme.small
            Layout.leftMargin: Theme.m; Layout.topMargin: Theme.l; Layout.bottomMargin: Theme.xs
        }
        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 2
            boundsBehavior: Flickable.StopAtBounds
            model: hub.state.collections
            delegate: NavItem {
                required property var modelData
                width: list.width
                candy: Theme.candy(modelData.id); text: modelData.name; count: modelData.count
                checked: sidebar.place === "library" && sidebar.collection === modelData.id
                onClicked: sidebar.chosen("library", modelData.id)
            }
        }
        NowSaving {
            Layout.fillWidth: true
            Layout.bottomMargin: Theme.s
            onOpened: sidebar.chosen("downloads", 0)
        }
        NavItem {
            Layout.fillWidth: true
            glyph: "\ue896"; text: "Downloads"
            count: sidebar.counts.failed || sidebar.counts.queued + sidebar.counts.downloading
            alert: sidebar.counts.failed > 0
            checked: sidebar.place === "downloads"
            onClicked: sidebar.chosen("downloads", 0)
        }
        NavItem {
            Layout.fillWidth: true
            glyph: "\ue713"; text: "Settings"
            checked: sidebar.place === "settings"
            onClicked: sidebar.chosen("settings", 0)
        }
    }
}
