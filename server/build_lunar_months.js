// Generate the lunar-to-civil lookup used for saved lunar birth dates.
// node build_lunar_months.js /path/to/lunar-1.7.7.js > lunar_months.json
const path = require('node:path');
const { LunarYear, Lunar } = require(path.resolve(process.argv[2]));
const lines = [];
for (let year = 1901; year <= 2100; year++) {
    const newYear = Lunar.fromYmd(year, 1, 1).getSolar().toYmd();
    const months = LunarYear.fromYear(year).getMonthsInYear();
    const lengths = months.map(m => m.isLeap() ? -m.getDayCount() : m.getDayCount());
    lines.push('  "' + year + '": ' + JSON.stringify([newYear, lengths]));
}
console.log('{\n' + lines.join(',\n') + '\n}');
