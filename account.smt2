(set-logic QF_LIA)
(declare-const count Int)
(declare-const identified Bool)
(declare-const change Bool)
(declare-const activity Bool)
(assert (<= 1 count 2))
(define-fun status () Int
  (ite (and (= bug 2) (not identified)) 2
  (ite (> count (ite (= bug 1) 0 1)) 1
  (ite (not identified) 2
  (ite (and change activity (distinct bug 3)) 3 0)))))
(define-fun eligible () Bool (and (= count 1) identified (not (and change activity))))
(define-fun safe () Bool (=> (= status 0) eligible))
(define-fun correct () Bool
  (and (= (= status 1) (= count 2))
       (= (= status 2) (and (= count 1) (not identified)))
       (= (= status 3) (and (= count 1) identified change activity))
       (= (= status 0) eligible)))
(assert (not (ite full correct safe)))
(check-sat)
