async page => {
  const checks = [], errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const check = (value, label) => { if (!value) throw Error(label); checks.push(label); };
  const control = async data => (await page.request.post('http://127.0.0.1:43186/control', { data })).json();
  await page.setViewportSize({ width:1440, height:1000 });
  await page.goto('about:blank');
  const setup = await control({ release_setup:true });
  await page.goto('http://127.0.0.1:43186/');
  let frame = page.frames().find(item => item.url().includes('/app'));
  const selectedBoard = title => frame.waitForFunction(title => document.querySelector('.board-selector-title')?.textContent === title, title);
  const button = name => frame.getByRole('button', { name, exact:true });
  const message = () => frame.getByRole('textbox', { name:'Message', exact:true });
  const switchBoard = async title => {
    await button('Switch Board').click();
    await frame.getByRole('menuitemradio', { name:title, exact:true }).click();
    await selectedBoard(title);
  };
  const ready = async name => {
    await button(name).waitFor();
    await frame.waitForFunction(name => Array.from(document.querySelectorAll('button')).some(item => (item.getAttribute('aria-label') || item.textContent).trim() === name && !item.disabled), name);
  };
  const reloadSelected = async () => {
    await page.reload();
    frame = page.frames().find(item => item.url().includes('/app'));
    await frame.locator('[data-thread="fixture-a"]').click();
    await ready('Check Send');
  };
  const dismiss = async () => { if (await button('Dismiss Error').count()) await button('Dismiss Error').click(); };
  try {
    await frame.getByRole('button', {name:'Edit Card Text',exact:true}).click();
    await frame.getByRole('textbox', { name:'Card Text', exact:true }).waitFor();
    await control({ hold_idea_response:true });
    await frame.getByRole('textbox', { name:'Card Text', exact:true }).fill('Keep the saved idea on the first board.');
    await page.waitForFunction(async () => (await fetch('/control', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({inspect:true}) }).then(response => response.json())).waiting_response);
    await switchBoard('Second Board');
    await control({ release_response:true });
    await page.waitForTimeout(3300);
    check(await frame.locator('.board-selector-title').textContent() === 'Second Board', 'A late idea response does not select another board');
    check(await frame.locator('.idea-card').count() === 0, 'A late idea response does not insert cards from another board');
    await button('Unlock Column Order').click();
    await button('Lock Column Order').waitFor();
    const boards = (await control({inspect:true})).boards;
    check(!boards[setup.other_board].columns_locked && boards.default.columns_locked, 'The next action changes only the selected board');
    const calls = await page.evaluate(() => window.fixture.calls);
    const switchIndex = calls.findIndex(call => call.name === 'select_board');
    check(calls.slice(switchIndex + 1).filter(call => ['read_board','read_run_status','set_column_lock'].includes(call.name)).every(call => call.arguments.board_id === setup.other_board), 'Later board requests carry the selected board ID');
    await switchBoard('Standard');
    await frame.getByRole('button', {name:'Edit Card Text',exact:true}).click();
    check(await frame.getByRole('textbox', {name:'Card Text',exact:true}).inputValue() === 'Keep the saved idea on the first board.', 'The delayed idea save retains its text');
    await switchBoard('Second Board');
    await frame.locator('[data-thread="fixture-a"]').click();

    await control({ block_checks:true });
    await control({ lose_queue_reply:true });
    await message().fill('Send this message once.');
    await button('Send Message').click();
    await ready('Check Send');
    check((await control({inspect:true})).accepted === 1, 'A lost queue reply has one accepted message');
    await page.screenshot({path:'.agent-work/release-fixes/send-unconfirmed.png'});
    await reloadSelected();
    check((await control({inspect:true})).accepted === 1, 'Reload finds the pending send without another admission');
    await control({block_checks:false});
    await button('Check Send').click();
    await button('Send Message').waitFor();
    check((await control({inspect:true})).accepted === 1, 'Check Send confirms the original queue entry without sending');
    check(Object.keys((await control({inspect:true})).boards[setup.other_board].pending).length === 0, 'The interface acknowledges the confirmed receipt');
    await message().fill('Send this message once.');
    await ready('Send Message');
    await button('Send Message').click();
    await frame.waitForFunction(() => document.querySelector('textarea[aria-label="Message"]').value === '');
    check((await control({inspect:true})).accepted === 2, 'A new identical message has a new admission');

    await control({block_checks:true});
    await control({lose_tool_reply:'send_chat_message'});
    await message().fill('Keep the receipt when the board reply is lost.');
    await button('Send Message').click();
    await ready('Check Send');
    check((await control({inspect:true})).accepted === 3, 'A lost board reply keeps the accepted receipt');
    await reloadSelected();
    await message().fill('Keep this later draft.');
    await control({block_checks:false});
    await button('Check Send').click();
    await ready('Send Message');
    check(await message().inputValue() === 'Keep this later draft.', 'Receipt recovery keeps a later draft');
    check((await control({inspect:true})).accepted === 3, 'A lost board reply does not cause another send');

    await control({block_checks:true});
    await control({lose_tool_reply:'prepare_chat_message'});
    await message().fill('Prepare without queue admission.');
    await button('Send Message').click();
    await ready('Check Send');
    check((await control({inspect:true})).accepted === 3, 'A lost prepare reply does not admit work');
    await reloadSelected();
    await control({block_checks:false});
    await button('Check Send').click();
    await button('Send Message').waitFor();
    check((await control({inspect:true})).accepted === 3, 'Check cancels a prepared send without admission');
    check(Object.keys((await control({inspect:true})).boards[setup.other_board].pending).length === 0, 'A cancelled prepared send releases the card');
    await dismiss();
    await message().fill('The next deliberate send is valid.');
    await button('Send Message').click();
    await frame.waitForFunction(() => document.querySelector('textarea[aria-label="Message"]').value === '');
    check((await control({inspect:true})).accepted === 4, 'A deliberate send works after prepare cancellation');
    check(errors.length === 0, 'No browser errors');
    await page.screenshot({path:'.agent-work/release-fixes/send-recovered.png'});
    return {checks, errors, accepted:(await control({inspect:true})).accepted};
  } finally {
    await control({release_response:true});
    await control({block_checks:false});
  }
}
