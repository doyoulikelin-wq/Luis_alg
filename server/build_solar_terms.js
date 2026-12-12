// Rebuild the backend's solar-term boundaries from the exact calendar shipped in Guigui iOS.
// node build_solar_terms.js /path/to/lunar-1.7.7.js > solar_terms.json
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const source = path.resolve(process.argv[2]);
const { Solar } = require(source);
const start = 1900, end = 2101;
const terms = '小寒 立春 惊蛰 清明 立夏 芒种 小暑 立秋 白露 寒露 立冬 大雪'.split(' ');
const years = [];
for (let year = start; year <= end; year++) {
    const table = Solar.fromYmd(year, 7, 1).getLunar().getJieQiTable();
    const timestamps = terms.map((key, month) => {
        const solar = table[key];
        if (solar.getYear() !== year || solar.getMonth() !== month + 1) {
            throw new Error('Unexpected Jie order at ' + year + key);
        }
        return Date.UTC(year, month, solar.getDay(), solar.getHour() - 8,
            solar.getMinute(), solar.getSecond()) / 1000;
    });
    years.push(timestamps);
}
const version = createHash('sha256').update(fs.readFileSync(source)).digest('hex');
const metadata = {calendar_sha256: version, start_year: start, end_year: end, term_names: terms};
console.log(JSON.stringify(metadata).slice(0, -1) + ',"years":[\n' +
    years.map(row => JSON.stringify(row)).join(',\n') + '\n]}');
