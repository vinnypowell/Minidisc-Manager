'use strict';
// Which recorder to open when more than one is connected. The app passes the selected one's USB position in MDM_USB
// ("bus:port.port", the same numbers Python's usb library reports). A helper opens that one or nothing: it never falls
// back to another recorder. Without MDM_USB (command line use) it opens a recorder only if there is just one candidate.
const portOf = device => device.busNumber + ':' + (device.portNumbers || []).join('.');

function pickingWebUSB(WebUSB, options) {
    const want = process.env.MDM_USB || '';
    let why = '';
    const webusb = new WebUSB(Object.assign({}, options, {
        devicesFound: async found => {
            const match = want ? found.filter(d => portOf(d.device) === want) : found;
            if (match.length === 1) return match[0];
            why = want
                ? 'The selected recorder is not on its USB port any more (or another program is using it). Nothing was sent to any other recorder. Press rescan.'
                : 'More than one recorder is connected. Select one in the app, or leave only one plugged in.';
            return undefined;
        },
    }));
    const request = webusb.requestDevice.bind(webusb);
    webusb.requestDevice = async filters => {
        try {
            return await request(filters);
        } catch (e) {
            if (why) throw new Error(why);
            throw e;
        }
    };
    webusb.whyNot = () => why;
    return webusb;
}

module.exports = { pickingWebUSB, portOf };
