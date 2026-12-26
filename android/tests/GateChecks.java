package local.codex.deck;
public class GateChecks {
    public static void main(String[] args) {
        Main.ApprovalGate g=new Main.ApprovalGate();
        String id="a1234567891234567891234567891234";
        String other="b1234567891234567891234567891234";
        assert !g.accept(id,"",1000);
        String k=g.begin(id,1000);assert !k.isEmpty();
        assert !g.accept(id,k,1100);
        assert !g.accept(id,k,2000);
        k=g.begin(id,2000);g.clear();assert !g.accept(id,k,5000);
        k=g.begin(id,2000);assert !g.accept(other,k,5000);
        k=g.begin(id,2000);assert !g.accept(id,k,92000);
        k=g.begin(id,2000);assert g.accept(id,k,2750);
        assert !g.accept(id,k,3000);
        k=g.begin(id,2000);g.begin(id,2010);assert !g.accept(id,k,3500);
        System.out.println("Native approval checks PASS");
    }
}
