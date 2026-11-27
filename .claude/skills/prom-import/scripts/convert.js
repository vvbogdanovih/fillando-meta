// Usage: node convert.js <jobs.json>  — jobs: [{ src, dest }]
// WebP quality 80, size unchanged — same as fillando-be src/modules/upload/upload.service.ts.
const fs = require('fs')
const path = require('path')
const sharp = require('sharp')

;(async () => {
	const jobs = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'))
	let bytes = 0
	for (const { src, dest } of jobs) {
		fs.mkdirSync(path.dirname(dest), { recursive: true })
		const info = await sharp(src).webp({ quality: 80 }).toFile(dest)
		bytes += info.size
	}
	console.log(`${jobs.length} files, ${Math.round(bytes / 1024)} KB`)
})().catch(e => {
	console.error(e)
	process.exit(1)
})
