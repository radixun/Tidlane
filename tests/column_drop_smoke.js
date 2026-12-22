async page => {
  const checks = [], errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const check = (value, label) => { if (!value) throw Error(label); checks.push(label); };
  const tool = async (name, args = {}) => {
    const response = await page.request.post('http://127.0.0.1:43186/tool', {data:{name, arguments:args}});
    const result = await response.json();
    if (result.isError) throw Error(JSON.stringify(result));
    return result.structuredContent;
  };
  await page.setViewportSize({width:1440, height:1000});
  const board = await tool('read_board');
  const scope = {board_id:board.board_id};
  for (let index = 0; index < 35; index++) {
    await tool('create_idea', {...scope, column_id:'not_started', text:`Check saved draft ${index + 1}.`});
  }
  await tool('move_card', {...scope, thread_id:'fixture-m', column_id:'not_started'});
  const withDraft = await tool('create_idea', {...scope, column_id:'not_started', text:'Start this draft after a long scroll.'});
  const draftId = withDraft.cards.filter(card => card.idea).at(-1).thread_id;
  await page.goto('http://127.0.0.1:43186/');
  const frame = page.frames().find(item => item.url().includes('/app'));
  const card = id => frame.locator(`[data-thread="${id}"]`);
  await card(draftId).waitFor();
  await frame.getByRole('button', {name:'Hide Input', exact:true}).click();
  await frame.locator('.board').hover({position:{x:30,y:200}});
  await page.mouse.wheel(0,20000);
  await frame.waitForFunction(() => document.querySelector('.board').scrollTop > document.querySelector('.board').clientHeight * 3);
  await frame.waitForTimeout(250);
  check(await frame.locator('.board').evaluate(element => element.scrollTop > element.clientHeight * 3), 'The board scrolls far below its first screen.');
  check(await frame.locator('.board').evaluate(board => {
    const headers = [...board.querySelectorAll('.column-header')];
    return headers.length > 1 && headers.every(header =>
      Math.abs(header.getBoundingClientRect().top - board.getBoundingClientRect().top) <= 1);
  }), 'Column headings stay at the top after a long scroll.');
  const dragAcross = async (id, destination) => {
    await card(id).scrollIntoViewIfNeeded();
    const source = await card(id).locator('.idea-text,.card-result').boundingBox();
    const target = await frame.locator(`[data-column="${destination}"]`).boundingBox();
    const x = target.x + target.width / 2, y = source.y + 18;
    const frameBox = await page.locator('iframe').boundingBox();
    const hit = await frame.evaluate(({x,y}) => document.elementFromPoint(x,y)?.closest('[data-column]')?.getAttribute('data-column'), {x:x-frameBox.x,y:y-frameBox.y});
    await page.screenshot({path:'.agent-work/column-drop/drop-area.png'});
    check(hit === destination, 'The adjacent column accepts a card at the visible source height.');
    await page.mouse.move(source.x+35, y);
    await page.mouse.down();
    await page.mouse.move(source.x+45,y,{steps:5});
    await page.mouse.move(x,y,{steps:20});
    await page.mouse.up();
  };
  await dragAcross('fixture-m','in_progress');
  await frame.waitForFunction(() => document.querySelector('[data-thread="fixture-m"]')?.closest('[data-column]')?.getAttribute('data-column') === 'in_progress');
  check(true, 'A real pointer drag moves the bottom chat card to a populated column.');
  await dragAcross(draftId,'in_progress');
  await card('fixture-idea-chat').waitFor();
  const receipt = await (await page.request.post('http://127.0.0.1:43186/control',{data:{inspect:true}})).json();
  check(receipt.accepted === 1, 'A bottom draft starts once through the fixture admission path.');
  check(await page.evaluate(() => fixture.links.length === 0), 'The board stays open after draft admission.');
  const persisted = await tool('read_board',scope);
  check(persisted.cards.find(item => item.thread_id === 'fixture-m')?.column_id === 'in_progress', 'The chat destination is saved.');
  await dragAcross('fixture-l','completed');
  await frame.waitForFunction(() => document.querySelector('[data-thread="fixture-l"]')?.closest('[data-column]')?.getAttribute('data-column') === 'completed');
  check(true, 'A real pointer drag moves a card to an empty column after a long scroll.');
  check(errors.length === 0, 'The browser reports no application errors.');
  return {checks,errors};
}
