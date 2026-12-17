import {chromium} from '@playwright/test'
import assert from 'node:assert/strict'
import path from 'node:path'
import {pathToFileURL} from 'node:url'
import fs from 'node:fs'
const pagePath=path.resolve(process.argv[2])
const edge='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
const browser=await chromium.launch({headless:true,...(fs.existsSync(edge)?{executablePath:edge}:{})})
try {
 const page=await browser.newPage({viewport:{width:1300,height:850}})
 const errors=[]
 page.on('pageerror',err=>errors.push(err.message))
 page.setDefaultTimeout(4500)
 await page.goto(pathToFileURL(pagePath).href)
 console.log(await page.locator('#message').textContent())
 assert.ok(await page.locator('#choose option').count())
 const selected=await page.evaluate(()=>index)
 const before=await page.evaluate(()=>JSON.stringify(active().bounds))
 const viewport=await page.locator('#view').getAttribute('viewBox')
 await page.click('#zoom')
 assert.notEqual(await page.locator('#view').getAttribute('viewBox'),viewport)
 await page.click('#zoom')
 assert.equal(await page.locator('#view').getAttribute('viewBox'),viewport)
 await page.click('#rect')
 await page.click('#edit')
 assert.equal(await page.locator('circle').count(),4)
 const corner=await page.locator('circle').first().boundingBox()
 const x=corner.x+corner.width/2,y=corner.y+corner.height/2
 await page.mouse.move(x,y)
 await page.mouse.down()
 await page.mouse.move(x+8,y+9)
 await page.mouse.up()
 assert.equal(await page.evaluate(()=>JSON.stringify(active().bounds)),before)
 assert.equal(await page.evaluate(()=>active().polygon[0][0][0]>Math.floor(active().bounds[0])),true)
 await page.click('#undo')
 await page.click('#draw')
 for(const [dx,dy] of [[9,9],[70,20],[25,80]])await page.mouse.click(x+dx,y+dy)
 await page.click('#close')
 assert.equal(await page.locator('circle').count(),3)
 await page.click('#restore')
 const downloading=page.waitForEvent('download')
 await page.click('#save')
 const file=await downloading
 const data=JSON.parse(fs.readFileSync(await file.path(),'utf8'))
 assert.equal(JSON.stringify(data.regions[selected].bounds),before)
 await page.locator('#open').setInputFiles(await file.path())
 await page.waitForTimeout(160)
 assert.equal(await page.locator('#choose option').count(),data.regions.length)
 assert.deepEqual(errors,[])
 console.log('PASS',data.regions.length)
}finally{await browser.close()}
