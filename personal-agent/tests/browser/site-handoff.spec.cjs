const {test, expect} = require('@playwright/test');
const ORIGIN = 'http://127.0.0.1:8765';

test.beforeEach(async ({context}) => {
  await context.route('**/*', route => new URL(route.request().url()).origin === ORIGIN
    ? route.continue() : route.abort());
});

for (const [site, label, task] of [
  ['jobs','모의 채용 사이트','지원 초안 검토'],
  ['shop','모의 쇼핑몰','장바구니 검토'],
]) {
  test(site + ': correct mock login returns to its own review card', async ({page}) => {
    await page.goto('/site-handoff.html');
    await page.getByRole('button',{name:label,exact:true}).click();
    await expect(page).toHaveURL(new RegExp('mock-login='+site+'$'));
    await page.getByRole('button',{name:'모의 로그인 성공',exact:true}).click();
    await expect(page).toHaveURL(ORIGIN+'/site-handoff.html');
    await expect(page.getByRole('heading',{name:task})).toBeVisible();
    await expect(page.getByRole('status')).toContainText('승인 대기');
    await page.reload();
    await expect(page.getByRole('status')).toContainText('승인 대기');
    await expect(page.getByRole('button',{name:/제출|결제|실행/})).toHaveCount(0);
  });
}

test('wrong-site login is rejected and cancelling returns without approval', async ({page}) => {
  await page.goto('/site-handoff.html');
  await page.getByRole('button',{name:'모의 채용 사이트',exact:true}).click();
  await page.goto('/site-handoff.html?mock-login=shop');
  await expect(page.getByRole('status')).toContainText('일치하는 로그인 요청이 없어요');
  await expect(page.getByRole('button',{name:'모의 로그인 성공'})).toHaveCount(0);
  await page.getByRole('button',{name:'작업 카드로 돌아가기'}).click();
  await page.getByRole('button',{name:'로그인 화면 열기'}).click();
  await page.getByRole('button',{name:'로그인 취소'}).click();
  await expect(page.getByRole('status')).toContainText('취소');
  await expect(page.getByRole('status')).not.toContainText('승인 대기');
});
