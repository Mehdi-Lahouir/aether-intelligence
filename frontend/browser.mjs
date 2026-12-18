import {chromium} from 'playwright-core';
import {randomUUID} from 'node:crypto';
import assert from 'node:assert/strict';

const browser=await chromium.connectOverCDP('http://127.0.0.1:9222');
const page=await browser.newPage({viewport:{width:1380,height:840}});
page.setDefaultTimeout(30000);
const errors=[];
page.on('console',m=>{if(m.type()==='error')console.log(m.text().split('?')[0].slice(0,200))});
page.on('pageerror',e=>errors.push(e.message));
page.on('response',r=>{if(r.status()>=400)console.log(r.status(),new URL(r.url()).pathname)});
const button=(name)=>page.getByRole('button',{name,exact:true});
const dialog=page.getByRole('dialog');
const name='test'+randomUUID().replaceAll('-','');
const email=name+'@example.test';
const password=randomUUID()+'Aa9';
const field=(key)=>page.locator('input[name="'+key+'"]');
const screenshot=async path=>page.screenshot({path:'/screenshots/'+path});
async function create(label,value){
  await dialog.getByRole('heading',{name:'Create '+label}).waitFor();
  await dialog.getByLabel('Name').fill(value);
  await dialog.getByRole('button',{name:'Create '+label}).click();
  await dialog.getByRole('heading',{name:'Create '+label}).waitFor({state:'hidden'});
}
async function upload(title,days){
  await button('Upload').click();
  await page.locator('input[type=file]').setInputFiles({
    name:title+'.txt', mimeType:'text/plain', buffer:Buffer.from('Annual leave is '+days+' days.')});
  await button('Upload file').click();
  await page.locator('.row').filter({hasText:title}).getByText('Ready').waitFor({timeout:75000});
}
try{
  await page.goto('http://localhost:4200/');
  await button('Create account').waitFor();
  await page.evaluate(()=>document.fonts.ready);
  await screenshot('landing.png');
  await page.setViewportSize({width:390,height:844});
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth));
  await screenshot('mobile.png');
  if(process.env.PREVIEW==='1')process.exit(0);
  await page.setViewportSize({width:1380,height:840});
  await button('Create account').click();
  await field('username').waitFor();
  for(const [id,val] of Object.entries({username:name,email,firstName:'Test',lastName:'Reader',password,'password-confirm':password}))
    await field(id).fill(val);
  await page.locator('form [type=submit]').last().click();
  let mail;
  for(let n=0;n<40&&!mail;n++){
    await page.waitForTimeout(1000);
    const list=await (await fetch('http://mailpit:8025/api/v1/messages')).json();
    mail=list.messages.find(m=>m.To[0].Address===email);
  }
  assert(mail,'Verification mail missing');
  const message=await (await fetch('http://mailpit:8025/api/v1/message/'+mail.ID)).json();
  const link=message.Text.match(/http:\/\/localhost:8080\/[^\s]+/)[0];
  await page.goto(link);
  await button('Create organization').click();
  await create('organization','Northwind');
  await create('workspace','People');
  await button('Switch workspace').click();
  await button('Create workspace').click();
  await create('workspace','Archive');
  await button('Switch workspace').click();
  await dialog.getByText('People',{exact:true}).click();
  await page.locator('.space strong',{hasText:'People'}).waitFor();
  console.log('Registration, email verification, login and workspace switching passed');
  await upload('Policy A',20);
  await button('New chat').click();
  const style=page.getByLabel('Answer style and language');
  await style.selectOption('fr');
  await page.getByLabel('Question',{exact:true}).fill('Combien de jours de congé annuel ai-je ?');
  await button('Send').click();
  await page.getByText('AI explanation',{exact:true}).waitFor({timeout:60000});
  await page.locator('article p').filter({hasText:/20 jours/}).waitFor();
  await page.locator('.chip').first().click();
  await dialog.locator('blockquote').filter({hasText:'Annual leave is 20 days.'}).waitFor();
  await button('Close').click();
  await style.selectOption('quote');
  console.log('French explanation with English source passed');
  await upload('Policy B',25);
  await screenshot('library.png');
  await button('New chat').click();
  await page.getByLabel('Question',{exact:true}).fill('annual leave');
  await button('Send').click();
  await page.locator('.chip').first().click();
  await dialog.locator('blockquote').filter({hasText:'Annual leave is'}).waitFor();
  await button('Close').click();
  await button('Search').click();
  await page.getByPlaceholder('Find a passage').fill('annual leave');
  await button('Run search').click();
  await page.locator('.hit').first().waitFor();
  console.log('Upload, indexing, chat, source inspection and search passed');
  await button('Research').click();
  await page.getByLabel('Question',{exact:true}).fill('Compare annual leave');
  await button('Send').click();
  await page.locator('article').getByText(/5 days/).first().waitFor({timeout:90000});
  await button('History').click();
  await page.locator('.panel .row').filter({hasText:'Compare annual leave'}).first().click();
  await page.locator('article .chip').nth(1).waitFor();
  await screenshot('report.png');
  await page.setViewportSize({width:390,height:844});
  await button('Navigation').click();
  await button('Documents').click();
  await page.getByText('Policy A',{exact:true}).first().waitFor();
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth));
  console.log('Cited report, history and mobile navigation passed');
  await button('Navigation').click();
  await page.locator('.profile').click();
  await button('Sign out').click();
  await button('Sign in to Aether').click();
  await field('username').fill(name);
  await field('password').fill(password);
  await page.locator('#kc-login').click();
  await page.getByLabel('Question',{exact:true}).waitFor();
  console.log('Logout and returning user sign-in passed');
  assert.deepEqual(errors,[]);
}catch(e){
  console.log(errors, new URL(page.url()).pathname);
  console.log((await page.locator('body').innerText()).slice(0,350));
  await screenshot('failure.png');
  throw e;
}finally{await browser.close()}
