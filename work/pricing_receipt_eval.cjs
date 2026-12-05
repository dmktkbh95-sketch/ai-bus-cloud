// Read-only deterministic pricing audit. Does not override model review, approve release, mutate ledger or call APIs.
function validatePricing(x){
 const integer=(n,min=0,max=1e9)=>Number.isSafeInteger(n)&&n>=min&&n<=max;
 const list=(v)=>Array.isArray(v)&&v.length>0&&v.length<=20&&new Set(v).size===v.length&&v.every(n=>integer(n,1));
 const a=x?.assumptions, rows=x?.rows;
 if(x?.type!=="pricing_sensitivity"||x.scope!=="hypothetical_not_actual_sales_or_demand"||!a||!list(a.prices)||!list(a.targets)||!integer(a.fee_bps,0,9999)||!integer(a.fixed_cost)||!integer(a.variable_cost)||!Array.isArray(rows)||rows.length!==a.prices.length*a.targets.length)return false;
 const keys=new Set();
 for(const r of rows){
  if(!r||!a.prices.includes(r.price_krw)||!a.targets.includes(r.target_krw)||!integer(r.required_sales,1,1e15)||!integer(r.gross_revenue_krw,1,Number.MAX_SAFE_INTEGER)||!integer(r.unit_contribution_krw,1))return false;
  const key=r.price_krw+":"+r.target_krw;if(keys.has(key))return false;keys.add(key);
  const unit=BigInt(r.price_krw)*BigInt(10000-a.fee_bps)-BigInt(a.variable_cost)*10000n;
  const need=(BigInt(r.target_krw)+BigInt(a.fixed_cost))*10000n;
  const count=BigInt(r.required_sales);
  if(unit<=0n||BigInt(r.unit_contribution_krw)*10000n!==unit||count*unit<need||(count-1n)*unit>=need||BigInt(r.gross_revenue_krw)!==count*BigInt(r.price_krw))return false;
 }
 return true;
}
function selftest(fixture){
 const clone=()=>JSON.parse(JSON.stringify(fixture));
 const cases=[["actual_receipt",fixture,true]];
 for(const [name,mutate] of [["overcount",x=>x.rows[0].required_sales++],["wrong_revenue",x=>x.rows[0].gross_revenue_krw++],["duplicate_row",x=>x.rows[1]=x.rows[0]],["missing_row",x=>x.rows.pop()],["wrong_margin",x=>x.rows[0].unit_contribution_krw++],["fee_out_of_range",x=>x.assumptions.fee_bps=10000],["unsupported_scope",x=>x.scope="actual_sales"],["fractional_count",x=>x.rows[0].required_sales=1.5],["duplicate_price",x=>x.assumptions.prices.push(x.assumptions.prices[0])]]){let x=clone();mutate(x);cases.push([name,x,false]);}
 return cases.map(([name,x,expected])=>({name,pass:validatePricing(x)===expected}));
}
const fixture={
  "assumptions": {
    "fee_bps": 2000,
    "fixed_cost": 0,
    "prices": [
      9900,
      14900
    ],
    "targets": [
      7420,
      74200,
      300000
    ],
    "variable_cost": 500
  },
  "rows": [
    {
      "gross_revenue_krw": 9900,
      "price_krw": 9900,
      "required_sales": 1,
      "target_krw": 7420,
      "unit_contribution_krw": 7420
    },
    {
      "gross_revenue_krw": 99000,
      "price_krw": 9900,
      "required_sales": 10,
      "target_krw": 74200,
      "unit_contribution_krw": 7420
    },
    {
      "gross_revenue_krw": 405900,
      "price_krw": 9900,
      "required_sales": 41,
      "target_krw": 300000,
      "unit_contribution_krw": 7420
    },
    {
      "gross_revenue_krw": 14900,
      "price_krw": 14900,
      "required_sales": 1,
      "target_krw": 7420,
      "unit_contribution_krw": 11420
    },
    {
      "gross_revenue_krw": 104300,
      "price_krw": 14900,
      "required_sales": 7,
      "target_krw": 74200,
      "unit_contribution_krw": 11420
    },
    {
      "gross_revenue_krw": 402300,
      "price_krw": 14900,
      "required_sales": 27,
      "target_krw": 300000,
      "unit_contribution_krw": 11420
    }
  ],
  "scope": "hypothetical_not_actual_sales_or_demand",
  "type": "pricing_sensitivity"
};
module.exports={validatePricing,selftest};
if(require.main===module){const results=selftest(fixture);console.log(JSON.stringify(results,null,2));if(!results.every(x=>x.pass))process.exitCode=1;}
