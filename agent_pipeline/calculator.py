import csv
import io
import re
from decimal import Decimal, ROUND_HALF_UP
from iat_agent.lambdas.lambda_type import LambdaFunction


def amount(value):
    return Decimal(re.sub(r'[^0-9.-]', '', value))


def calculate(evidence):
    policies = []
    sources = []
    for role in ('document_1', 'document_2'):
        items = [e for e in evidence if e['metadata']['document_role'] == role]
        sections = {e['metadata']['section_number']: e for e in items}
        if not all(n in sections for n in range(1,10)):
            raise ValueError('Required numbered sections 1–9 are missing. This version supports the supplied policy format only.')
        rows = {}
        for e in items:
            for row in csv.reader(io.StringIO(e['text']), delimiter='|'):
                if len(row)>1: rows[row[0].strip()] = [x.strip() for x in row[1:]]
        def get(key): return amount(rows[key][0])
        base, cash, restoration = get('Base Hospitalization Cover'), get('Hospital Daily Cash Benefit'), get('Restoration Benefit')
        gross = base + cash + restoration
        claims = get('Number of Claims Registered')
        expected_discount = gross * Decimal('.10') if claims == 0 else Decimal(0)
        online = gross * Decimal('.02')
        expected_net = gross + Decimal(600) - expected_discount - online
        expected_total = (expected_net * Decimal('1.18')).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
        actual = get('Total Annual Premium Payable')
        gaps = []
        if 'Fixed ₹600' not in sections[8]['text'] or '10% of Gross Basic Premium' not in sections[8]['text'] or '2% of Gross Basic Premium' not in sections[8]['text'] or '18% of Net Premium Before Tax' not in sections[8]['text']:
            gaps.append('Calculation rules differ from the supported sample format; manual review is required.')
        age = int(get('Age at Renewal')); insured = get('Base Sum Insured')
        age_band = next((values for key, values in rows.items() if re.fullmatch(r'\d+[–-]\d+ Years',key) and int(re.split('[–-]',key)[0]) <= age <= int(re.split('[–-]',key)[1].split()[0])), None)
        if not age_band or insured not in (Decimal(500000),Decimal(1000000)):
            gaps.append('Age band or sum insured is unsupported.')
        elif amount(age_band[0 if insured==500000 else 1]) != base:
            gaps.append('Base premium does not match the age/sum-insured rate chart.')
        checks = [('Gross Basic Premium',gross),('Add: Medical Loading',Decimal(600)),
                  ('Less: Claim-Free Renewal Discount',expected_discount),('Less: Online Renewal Discount',online),
                  ('Net Premium Before Tax',expected_net),('Total Annual Premium Payable',expected_total)]
        for label, expected in checks:
            if get(label) != expected: gaps.append(f'{label}: charged {get(label):.2f}; rule-based amount {expected:.2f}.')
        # Validate tax against the billed net separately from eligibility.
        tax = (get('Net Premium Before Tax')*Decimal('.09')).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
        if get('Add: CGST (9%)') != tax or get('Add: SGST (9%)') != tax:
            gaps.append('Tax lines do not reconcile with the billed net premium.')
        start = rows['Policy Start Date'][0]
        policies.append({'role':role,'filename':items[0]['metadata']['filename'], 'start_date':start,
                         'policy_number':rows['Policy Number'][0],'product':rows['Product Name'][0],
                         'premium':str(actual),'expected_premium':str(expected_total),'base':str(base),
                         'gross':str(gross),'medical_loading':str(get('Add: Medical Loading')),
                         'claim_discount':str(get('Less: Claim-Free Renewal Discount')),
                         'online_discount':str(get('Less: Online Renewal Discount')),
                         'tax':str(get('Add: CGST (9%)')+get('Add: SGST (9%)')),
                         'age':age,'sum_insured':str(insured),'claims':str(claims),'gaps':gaps})
        for n in range(1,10):
            e=sections[n];m=e['metadata']
            sources.append({'id':f'{role}-S{n}','filename':m['filename'],'pages':m['page_numbers'],
                            'section':m['section_name'],'excerpt':e['text']})
    previous,current=policies
    if previous['policy_number']!=current['policy_number'] or previous['product']!=current['product']:
        raise ValueError('The two documents must belong to the same policy and product.')
    from datetime import datetime
    if datetime.strptime(previous['start_date'],'%d %B %Y') >= datetime.strptime(current['start_date'],'%d %B %Y'):
        raise ValueError('Previous policy must precede current policy. Swap the upload slots.')
    delta=Decimal(current['premium'])-Decimal(previous['premium'])
    gaps=previous['gaps']+current['gaps']
    outcome=('No premium increase detected' if delta<=0 and not gaps else
             'Further investigation required' if gaps else 'Increase justified')
    factors=[]
    for key,label,sign in [('base','Base cover',1),('medical_loading','Medical loading',1),
                           ('claim_discount','Claim-free discount',-1),('online_discount','Online discount',-1),('tax','Tax',1)]:
        change=(Decimal(current[key])-Decimal(previous[key]))*sign
        factors.append({'factor':label,'previous':previous[key],'current':current[key],'premium_effect':str(change)})
    unexplained=(Decimal(current['premium'])-Decimal(current['expected_premium']))-(Decimal(previous['premium'])-Decimal(previous['expected_premium']))
    if gaps and delta>0 and Decimal(0)<unexplained<delta: outcome='Increase partially explained'
    return {'outcome':outcome,'policies':policies,'difference':str(delta),
            'percentage_change':str((delta/Decimal(previous['premium'])*100).quantize(Decimal('.01'))) if Decimal(previous['premium']) else None,
            'factors':factors,'investigation_required':bool(gaps),'missing_information':gaps,
            'unexplained_change':str(unexplained),'sources':sources,
            'rule_scope':'Calculations use the supplied sample policy rules; no external insurance rules are applied.'}


class PremiumCalculator(LambdaFunction):
    def __call__(self):
        return calculate(self.config)
