async page => {
  const checks = [], errors = [];
  const check = (value, label) => { if (!value) throw Error(label); checks.push(label); };
  page.on('pageerror', error => errors.push(error.message));
  const control = async data => (await page.request.post('http://127.0.0.1:43186/control', {data})).json();
  await page.goto('about:blank');
  await control({release_setup:true});
  await page.goto('http://127.0.0.1:43186/');
  let frame = page.frames().find(item => item.url().includes('/app'));
  const button = name => frame.getByRole('button', {name, exact:true});
  let card = frame.locator('[data-thread="fixture-a"]');
  await card.waitFor();
  check(await button('Create Card').innerText().then(text => text.trim() === 'Create Card'), 'The editor displays the name of the action.');
  check(await frame.locator('.work-composer').evaluate(form => {
    const box = form.getBoundingClientRect();
    const board = document.querySelector('.board').getBoundingClientRect();
    return box.bottom <= innerHeight && board.bottom <= box.top + 1;
  }), 'The editor stays below the board and inside the window.');
  await button('Card Options: Search Notes').click();
  check(await frame.locator('.swatch').count() === 20, 'Card Settings has 20 colors.');
  check(await button('Save Settings').count() === 0, 'Card colors save without a separate Save control.');
  await frame.locator('.swatch[data-color="15"]').click();
  await frame.waitForFunction(() => document.querySelector('[data-thread="fixture-a"]')?.dataset.color === '15');
  check(await frame.getByRole('dialog').isVisible(), 'Color saving keeps Card Settings open.');
  await button('Close').click();
  await page.reload();
  frame = page.frames().find(item => item.url().includes("/app"));
  card = frame.locator('[data-thread="fixture-a"]');
  await card.waitFor();
  check(await card.getAttribute('data-color') === '15', 'The card color persists after reload.');
  await button('View Options').click();
  check(await frame.getByRole('menuitem', {name:'New Column',exact:true}).isVisible(), 'The View menu retains column creation');
  await button('View Options').click();
    for (const theme of ['light','dark']) {
      const current = await frame.evaluate(() => document.documentElement.dataset.theme);
      if (current !== theme) await page.getByRole('button',{name:'Light / Dark',exact:true}).click();
      await frame.waitForFunction(theme => document.documentElement.dataset.theme === theme, theme);
      check(await frame.locator('.card-title-text').evaluateAll(items => items.every(item => getComputedStyle(item).webkitLineClamp === 'none' && getComputedStyle(item).textOverflow !== 'ellipsis')), `Cards keep complete titles in ${theme} mode`);
      await page.screenshot({animations:'disabled',path:`.agent-work/release-fixes/cards-${theme}-checked.png`});
    }
  await card.click();
  const input = frame.getByRole('textbox',{name:'Message',exact:true});
  await frame.locator('input[type=file]').setInputFiles({name:'selected.txt',mimeType:'text/plain',buffer:Buffer.from('File selection test.')});
  await frame.getByRole('button',{name:'Remove attachment: selected.txt',exact:true}).waitFor();
  await frame.locator('.work-composer').evaluate(form => {
    const transfer = new DataTransfer(); transfer.items.add(new File(['Drop test.'],'dropped.txt',{type:'text/plain'}));
    form.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:transfer}));
  });
  await frame.getByRole('button',{name:'Remove attachment: dropped.txt',exact:true}).waitFor();
  await input.evaluate(input => {
    const data = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aBWsAAAAASUVORK5CYII='), character => character.charCodeAt(0));
    const transfer = new DataTransfer(); transfer.items.add(new File([data],'pasted.png',{type:'image/png'}));
    input.dispatchEvent(new ClipboardEvent('paste',{bubbles:true,cancelable:true,clipboardData:transfer}));
  });
  await frame.getByRole('button',{name:'Remove attachment: pasted.png',exact:true}).waitFor();
  check(await frame.locator('.attachment').count() === 3, 'File selection, file drop, and image paste retain all attachments');
  check((await control({inspect:true})).accepted === 0, 'Attachments do not send work before Send');
  await input.fill('Send the three attachments once.');
  await control({block_checks:true});
  await control({lose_queue_reply:true});
  try {
    await button('Send Message').click();
    await button('Check Send').waitFor();
    await frame.waitForFunction(() => !document.querySelector('textarea[aria-label="Message"]').disabled);
    await input.fill('Keep the next draft and file.');
    await frame.locator('input[type=file]').setInputFiles({name:'next.txt',mimeType:'text/plain',buffer:Buffer.from('Next file.')});
    await frame.getByRole('button',{name:'Remove attachment: next.txt',exact:true}).waitFor();
    await control({block_checks:false});
    await button('Check Send').click();
    await button('Send Message').waitFor();
    check(await input.inputValue() === 'Keep the next draft and file.' && await frame.locator('.attachment').count() === 4, 'Recovery keeps a later draft and its changed attachment list');
    check((await control({inspect:true})).accepted === 1, 'Attachment recovery uses one queue admission');
    const sent = await page.evaluate(() => window.fixture.calls.filter(call => call.name === 'send_chat_message'));
    check(sent.length === 1 && sent[0].arguments.attachments.length === 3, 'Send contains exactly the submitted attachments');
    await page.screenshot({animations:'disabled',path:'.agent-work/release-fixes/attachments-dark.png'});
    check(errors.length === 0, 'No browser errors');
    return {checks,errors};
  } finally { await control({block_checks:false}); }
}
